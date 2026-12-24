import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('metrics', Path(__file__).resolve().parents[1] / 'engine/source/ballontranslator/utils/lx_ocr_metrics.py')
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)


class OCRMetrics(unittest.TestCase):
    def test_caps_and_height_original_pixels(self):
        tsv = 'block_num\tpar_num\tline_num\theight\tconf\ttext\n1\t1\t1\t56\t95\tHELLO\n1\t1\t1\t58\t95\tWORLD\n1\t1\t2\t130\t15\tNOISE\n'
        self.assertEqual(metrics.parse_tesseract_tsv(tsv), ('HELLO WORLD', 28.5, True))

    def test_mixed_case_and_uncertain(self):
        mixed = 'block_num\tpar_num\tline_num\theight\tconf\ttext\n1\t1\t1\t50\t95\tHello\n1\t1\t1\t54\t95\tworld\n'
        self.assertEqual(metrics.parse_tesseract_tsv(mixed), ('Hello world', 0.0, False))
        self.assertEqual(metrics.parse_tesseract_tsv(mixed.replace('95', '10')), ('', 0.0, False))
