from importlib.util import find_spec
from pathlib import Path
import struct
import sys
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin' / 'figurepress'))
from png_export import png_from_svg


class ScenePngTests(unittest.TestCase):
    @unittest.skipUnless(find_spec('resvg'), 'optional resvg wheel')
    def test_solid_colour_reaches_raster_at_both_scales(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20" fill="#18a2be"/></svg>'
        for width, expected_size in ((None, (40, 20)), (72, (72, 36))):
            png = png_from_svg(svg, width)
            self.assertEqual(struct.unpack_from('>II', png, 16), expected_size)
            data, offset = [], 8
            while offset < len(png):
                length = struct.unpack_from('>I', png, offset)[0]
                if png[offset + 4:offset + 8] == b'IDAT':
                    data.append(png[offset + 8:offset + 8 + length])
                offset += 12 + length
            # For the first pixel every PNG row predictor has zero left and upper neighbours.
            first_scanline = zlib.decompress(b''.join(data))
            self.assertEqual(first_scanline[1:5], bytes((0x18, 0xA2, 0xBE, 0xFF)))


if __name__ == '__main__':
    unittest.main()
