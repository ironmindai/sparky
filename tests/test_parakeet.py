"""Parakeet loading: finding Handy's model, and falling back on machines without a GPU or Vulkan."""
import os
import sys
import tempfile
import types
import unittest
import numpy  # noqa: F401 - imported once, up front: it cannot be re-imported after patch.dict evicts it
from unittest import mock

from sparky import ears


class FakeLib(types.ModuleType):
    """A stand-in for transcribe_cpp: `devices` is what it reports, `gpu_fails` makes Vulkan loads raise."""

    def __init__(self, devices=(), gpu_fails=False):
        super().__init__('transcribe_cpp')
        self.devices, self.gpu_fails, self.loaded = list(devices), gpu_fails, []
        self.set_log_callback = lambda cb: None

    def backends(self):
        return self.devices

    def Model(self, path, backend='auto', device=None):  # noqa: N802 - mirrors the real class
        if backend == 'vulkan' and self.gpu_fails:
            raise RuntimeError('vulkan device lost')
        self.loaded.append(backend)
        return types.SimpleNamespace(session=lambda n_threads: types.SimpleNamespace(run=lambda audio: None))


def dev(kind, device_type, desc):
    return types.SimpleNamespace(kind=kind, device_type=device_type, description=desc)


GPU, IGPU, CPU = dev('vulkan', 'gpu', 'RTX'), dev('vulkan', 'igpu', 'Intel'), dev('cpu', 'cpu', 'CPU')


def load(lib, device, model='/some/m.gguf'):
    e = ears.Ears.__new__(ears.Ears)
    e.model_name, e.device, e.parakeet = model, device, False
    with mock.patch.dict(sys.modules, {'transcribe_cpp': lib}):
        e._load_parakeet()
    return e


class Backend(unittest.TestCase):
    def test_default_cpu_setting_never_touches_the_gpu(self):
        lib = FakeLib([GPU, CPU])
        e = load(lib, 'cpu')
        self.assertEqual(lib.loaded, ['cpu'])
        self.assertTrue(e.backend.endswith('on cpu'))

    def test_auto_prefers_the_discrete_gpu(self):
        lib = FakeLib([IGPU, GPU, CPU])
        e = load(lib, 'auto')
        self.assertEqual(lib.loaded, ['vulkan'])
        self.assertTrue(e.backend.endswith('on RTX'))

    def test_auto_takes_an_integrated_gpu_when_it_is_all_there_is(self):
        self.assertTrue(load(FakeLib([IGPU, CPU]), 'auto').backend.endswith('on Intel'))

    def test_no_vulkan_device_falls_back_to_cpu(self):
        lib = FakeLib([CPU])
        self.assertTrue(load(lib, 'auto').backend.endswith('on cpu'))
        self.assertEqual(lib.loaded, ['cpu'])

    def test_a_gpu_that_fails_to_load_falls_back_to_cpu(self):
        lib = FakeLib([GPU, CPU], gpu_fails=True)
        self.assertTrue(load(lib, 'auto').backend.endswith('on cpu'))
        self.assertEqual(lib.loaded, ['cpu'])


class Finding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {'XDG_DATA_HOME': self.tmp.name + '/data',
                                                'HF_HUB_CACHE': self.tmp.name + '/hf'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def touch(self, rel):
        path = os.path.join(self.tmp.name, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, 'w').close()
        return path

    def test_nothing_downloaded(self):
        self.assertIsNone(ears.find_handy_parakeet())

    def test_handys_own_folder(self):
        p = self.touch('data/com.pais.handy/models/parakeet-x.gguf')
        self.assertEqual(ears.find_handy_parakeet(), p)

    def test_huggingface_cache(self):
        p = self.touch('hf/models--handy-computer--parakeet-unified-en-0.6b-gguf/snapshots/abc/m-Q8_0.gguf')
        self.assertEqual(ears.find_handy_parakeet(), p)

    def test_handys_folder_wins(self):
        self.touch('hf/models--a--parakeet-b/snapshots/abc/m.gguf')
        p = self.touch('data/com.pais.handy/models/parakeet-x.gguf')
        self.assertEqual(ears.find_handy_parakeet(), p)

    def test_other_models_in_the_cache_are_ignored(self):
        self.touch('hf/models--x--whisper-large/snapshots/abc/m.gguf')
        self.assertIsNone(ears.find_handy_parakeet())

    def test_missing_model_falls_back_to_whisper_instead_of_going_deaf(self):
        e = ears.Ears.__new__(ears.Ears)
        e.model_name, e.device, e.parakeet = 'parakeet', 'auto', False
        with mock.patch.object(e, '_load_parakeet', side_effect=FileNotFoundError('none')), \
                mock.patch.dict(sys.modules, {'faster_whisper': mock.MagicMock()}):
            try:
                e._load()
            except Exception:  # noqa: BLE001 - only the choice of model matters here
                pass
        self.assertEqual(e.model_name, 'base.en')


if __name__ == '__main__':
    unittest.main()
