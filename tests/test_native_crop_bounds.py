import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from editor_worker import native_crop_bounds
class NativeCrop(unittest.TestCase):
    def test_preserves_configured_size(self):
        original=(40,234,411,335)
        x0,y0,x1,y1=native_crop_bounds(original,1080,1550,512)
        self.assertLessEqual(max(x1-x0,y1-y0),512)
        self.assertEqual((x1-x0,y1-y0),(512,512))
        self.assertLess(x0,original[0])
        self.assertGreater(x1,original[2])
        self.assertGreater(y1,original[3])
    def test_context_is_native_and_not_reflected_at_page_edge(self):
        self.assertEqual(native_crop_bounds((56,728,427,827),1080,1550,512),(0,521,512,1033))
        self.assertEqual(native_crop_bounds((56,728,427,827),470,1550,512),(0,521,470,1033))
    def test_large_region_preserves_context(self):
        self.assertEqual(native_crop_bounds((100,200,700,800),1000,1200,512),(0,0,956,1056))
    def test_clamps_edges(self):
        self.assertEqual(native_crop_bounds((0,0,10,10),200,300,512),(0,0,58,58))
if __name__=='__main__':unittest.main()
