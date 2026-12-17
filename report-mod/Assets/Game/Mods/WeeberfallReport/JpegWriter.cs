// Small baseline JPEG encoder (4:4:4, standard Huffman tables) so marks can be encoded on a worker thread
// (Unity 2019.4's EncodeToJPG only runs on the main thread and would itself cause a hitch).
using System;
using System.IO;

namespace WeeberfallReport
{
    public static class JpegWriter
    {
        static readonly byte[] ZigZag = {
            0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,7,14,21,28,
            35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,39,46,53,60,61,54,47,55,62,63 };
        static readonly byte[] StdLum = {
            16,11,10,16,24,40,51,61,12,12,14,19,26,58,60,55,14,13,16,24,40,57,69,56,14,17,22,29,51,87,80,62,
            18,22,37,56,68,109,103,77,24,35,55,64,81,104,113,92,49,64,78,87,103,121,120,101,72,92,95,98,112,100,103,99 };
        static readonly byte[] StdChr = {
            17,18,24,47,99,99,99,99,18,21,26,66,99,99,99,99,24,26,56,99,99,99,99,99,47,66,99,99,99,99,99,99,
            99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99 };
        static readonly byte[] DcLumBits = { 0,1,5,1,1,1,1,1,1,0,0,0,0,0,0,0 };
        static readonly byte[] DcLumVal = { 0,1,2,3,4,5,6,7,8,9,10,11 };
        static readonly byte[] DcChrBits = { 0,3,1,1,1,1,1,1,1,1,1,0,0,0,0,0 };
        static readonly byte[] DcChrVal = { 0,1,2,3,4,5,6,7,8,9,10,11 };
        static readonly byte[] AcLumBits = { 0,2,1,3,3,2,4,3,5,5,4,4,0,0,1,0x7d };
        static readonly byte[] AcLumVal = {
            0x01,0x02,0x03,0x00,0x04,0x11,0x05,0x12,0x21,0x31,0x41,0x06,0x13,0x51,0x61,0x07,0x22,0x71,0x14,0x32,0x81,0x91,0xa1,0x08,
            0x23,0x42,0xb1,0xc1,0x15,0x52,0xd1,0xf0,0x24,0x33,0x62,0x72,0x82,0x09,0x0a,0x16,0x17,0x18,0x19,0x1a,0x25,0x26,0x27,0x28,
            0x29,0x2a,0x34,0x35,0x36,0x37,0x38,0x39,0x3a,0x43,0x44,0x45,0x46,0x47,0x48,0x49,0x4a,0x53,0x54,0x55,0x56,0x57,0x58,0x59,
            0x5a,0x63,0x64,0x65,0x66,0x67,0x68,0x69,0x6a,0x73,0x74,0x75,0x76,0x77,0x78,0x79,0x7a,0x83,0x84,0x85,0x86,0x87,0x88,0x89,
            0x8a,0x92,0x93,0x94,0x95,0x96,0x97,0x98,0x99,0x9a,0xa2,0xa3,0xa4,0xa5,0xa6,0xa7,0xa8,0xa9,0xaa,0xb2,0xb3,0xb4,0xb5,0xb6,
            0xb7,0xb8,0xb9,0xba,0xc2,0xc3,0xc4,0xc5,0xc6,0xc7,0xc8,0xc9,0xca,0xd2,0xd3,0xd4,0xd5,0xd6,0xd7,0xd8,0xd9,0xda,0xe1,0xe2,
            0xe3,0xe4,0xe5,0xe6,0xe7,0xe8,0xe9,0xea,0xf1,0xf2,0xf3,0xf4,0xf5,0xf6,0xf7,0xf8,0xf9,0xfa };
        static readonly byte[] AcChrBits = { 0,2,1,2,4,4,3,4,7,5,4,4,0,1,2,0x77 };
        static readonly byte[] AcChrVal = {
            0x00,0x01,0x02,0x03,0x11,0x04,0x05,0x21,0x31,0x06,0x12,0x41,0x51,0x07,0x61,0x71,0x13,0x22,0x32,0x81,0x08,0x14,0x42,0x91,
            0xa1,0xb1,0xc1,0x09,0x23,0x33,0x52,0xf0,0x15,0x62,0x72,0xd1,0x0a,0x16,0x24,0x34,0xe1,0x25,0xf1,0x17,0x18,0x19,0x1a,0x26,
            0x27,0x28,0x29,0x2a,0x35,0x36,0x37,0x38,0x39,0x3a,0x43,0x44,0x45,0x46,0x47,0x48,0x49,0x4a,0x53,0x54,0x55,0x56,0x57,0x58,
            0x59,0x5a,0x63,0x64,0x65,0x66,0x67,0x68,0x69,0x6a,0x73,0x74,0x75,0x76,0x77,0x78,0x79,0x7a,0x82,0x83,0x84,0x85,0x86,0x87,
            0x88,0x89,0x8a,0x92,0x93,0x94,0x95,0x96,0x97,0x98,0x99,0x9a,0xa2,0xa3,0xa4,0xa5,0xa6,0xa7,0xa8,0xa9,0xaa,0xb2,0xb3,0xb4,
            0xb5,0xb6,0xb7,0xb8,0xb9,0xba,0xc2,0xc3,0xc4,0xc5,0xc6,0xc7,0xc8,0xc9,0xca,0xd2,0xd3,0xd4,0xd5,0xd6,0xd7,0xd8,0xd9,0xda,
            0xe2,0xe3,0xe4,0xe5,0xe6,0xe7,0xe8,0xe9,0xea,0xf2,0xf3,0xf4,0xf5,0xf6,0xf7,0xf8,0xf9,0xfa };

        class Huff { public ushort[] code = new ushort[256]; public byte[] size = new byte[256]; }

        static Huff Build(byte[] bits, byte[] vals)
        {
            var h = new Huff();
            int k = 0, code = 0;
            for (int len = 1; len <= 16; len++)
            {
                for (int i = 0; i < bits[len - 1]; i++)
                {
                    h.code[vals[k]] = (ushort)code;
                    h.size[vals[k]] = (byte)len;
                    k++; code++;
                }
                code <<= 1;
            }
            return h;
        }

        class BitOut
        {
            public MemoryStream s; int acc; int n;
            public void Put(int code, int size)
            {
                acc = (acc << size) | (code & ((1 << size) - 1));
                n += size;
                while (n >= 8)
                {
                    int b = (acc >> (n - 8)) & 0xFF;
                    s.WriteByte((byte)b);
                    if (b == 0xFF) s.WriteByte(0);
                    n -= 8;
                }
                acc &= (1 << n) - 1;
            }
            public void Flush() { if (n > 0) Put(0x7F, 7 - ((n - 1) % 8)); }
        }

        static void Marker(MemoryStream s, int m, int len) { s.WriteByte(0xFF); s.WriteByte((byte)m); s.WriteByte((byte)(len >> 8)); s.WriteByte((byte)len); }

        static float[] Scale(byte[] std, int quality, byte[] outTable)
        {
            int q = quality < 50 ? 5000 / quality : 200 - quality * 2;
            var f = new float[64];
            for (int i = 0; i < 64; i++)
            {
                int v = (std[i] * q + 50) / 100;
                v = Math.Max(1, Math.Min(255, v));
                outTable[i] = (byte)v;
            }
            // AAN scale factors folded in
            double[] aan = { 1.0, 1.387039845, 1.306562965, 1.175875602, 1.0, 0.785694958, 0.541196100, 0.275899379 };
            for (int r = 0; r < 8; r++)
                for (int c = 0; c < 8; c++)
                    f[r * 8 + c] = (float)(1.0 / (outTable[r * 8 + c] * aan[r] * aan[c] * 8.0));
            return f;
        }

        // rgba: 4 bytes per pixel, rows bottom-up when bottomUp (Unity readback order).
        public static byte[] Encode(byte[] rgba, int w, int h, int quality, bool bottomUp)
        {
            quality = Math.Max(1, Math.Min(100, quality));
            var qL = new byte[64]; var qC = new byte[64];
            float[] fL = Scale(StdLum, quality, qL), fC = Scale(StdChr, quality, qC);
            Huff dcL = Build(DcLumBits, DcLumVal), acL = Build(AcLumBits, AcLumVal), dcC = Build(DcChrBits, DcChrVal), acC = Build(AcChrBits, AcChrVal);
            var s = new MemoryStream(w * h / 4 + 1024);
            s.WriteByte(0xFF); s.WriteByte(0xD8);
            Marker(s, 0xE0, 16); s.Write(new byte[] { (byte)'J', (byte)'F', (byte)'I', (byte)'F', 0, 1, 1, 0, 0, 1, 0, 1, 0, 0 }, 0, 14);
            Marker(s, 0xDB, 132);
            s.WriteByte(0); for (int i = 0; i < 64; i++) s.WriteByte(qL[ZigZag[i]]);
            s.WriteByte(1); for (int i = 0; i < 64; i++) s.WriteByte(qC[ZigZag[i]]);
            Marker(s, 0xC0, 17); s.WriteByte(8); s.WriteByte((byte)(h >> 8)); s.WriteByte((byte)h); s.WriteByte((byte)(w >> 8)); s.WriteByte((byte)w);
            s.WriteByte(3); s.Write(new byte[] { 1, 0x11, 0, 2, 0x11, 1, 3, 0x11, 1 }, 0, 9);
            WriteHuff(s, 0x00, DcLumBits, DcLumVal); WriteHuff(s, 0x10, AcLumBits, AcLumVal);
            WriteHuff(s, 0x01, DcChrBits, DcChrVal); WriteHuff(s, 0x11, AcChrBits, AcChrVal);
            Marker(s, 0xDA, 12); s.Write(new byte[] { 3, 1, 0x00, 2, 0x11, 3, 0x11, 0, 63, 0 }, 0, 10);

            var bo = new BitOut { s = s };
            var Y = new float[64]; var U = new float[64]; var V = new float[64];
            int pY = 0, pU = 0, pV = 0;
            for (int by = 0; by < h; by += 8)
                for (int bx = 0; bx < w; bx += 8)
                {
                    for (int y = 0; y < 8; y++)
                    {
                        int sy = Math.Min(by + y, h - 1);
                        int row = bottomUp ? (h - 1 - sy) : sy;
                        for (int x = 0; x < 8; x++)
                        {
                            int sx = Math.Min(bx + x, w - 1);
                            int o = (row * w + sx) * 4;
                            float r = rgba[o], g = rgba[o + 1], b = rgba[o + 2];
                            int k = y * 8 + x;
                            Y[k] = 0.299f * r + 0.587f * g + 0.114f * b - 128f;
                            U[k] = -0.168736f * r - 0.331264f * g + 0.5f * b;
                            V[k] = 0.5f * r - 0.418688f * g - 0.081312f * b;
                        }
                    }
                    pY = Block(bo, Y, fL, pY, dcL, acL);
                    pU = Block(bo, U, fC, pU, dcC, acC);
                    pV = Block(bo, V, fC, pV, dcC, acC);
                }
            bo.Flush();
            s.WriteByte(0xFF); s.WriteByte(0xD9);
            return s.ToArray();
        }

        static void WriteHuff(MemoryStream s, int id, byte[] bits, byte[] vals)
        {
            Marker(s, 0xC4, 3 + 16 + vals.Length);
            s.WriteByte((byte)id); s.Write(bits, 0, 16); s.Write(vals, 0, vals.Length);
        }

        static void Fdct(float[] d)
        {
            for (int p = 0; p < 2; p++)
                for (int i = 0; i < 8; i++)
                {
                    int o = p == 0 ? i * 8 : i, st = p == 0 ? 1 : 8;
                    float d0 = d[o], d1 = d[o + st], d2 = d[o + 2 * st], d3 = d[o + 3 * st], d4 = d[o + 4 * st], d5 = d[o + 5 * st], d6 = d[o + 6 * st], d7 = d[o + 7 * st];
                    float t0 = d0 + d7, t7 = d0 - d7, t1 = d1 + d6, t6 = d1 - d6, t2 = d2 + d5, t5 = d2 - d5, t3 = d3 + d4, t4 = d3 - d4;
                    float t10 = t0 + t3, t13 = t0 - t3, t11 = t1 + t2, t12 = t1 - t2;
                    d[o] = t10 + t11; d[o + 4 * st] = t10 - t11;
                    float z1 = (t12 + t13) * 0.707106781f;
                    d[o + 2 * st] = t13 + z1; d[o + 6 * st] = t13 - z1;
                    t10 = t4 + t5; t11 = t5 + t6; t12 = t6 + t7;
                    float z5 = (t10 - t12) * 0.382683433f, z2 = 0.541196100f * t10 + z5, z4 = 1.306562965f * t12 + z5, z3 = t11 * 0.707106781f;
                    float z11 = t7 + z3, z13 = t7 - z3;
                    d[o + 5 * st] = z13 + z2; d[o + 3 * st] = z13 - z2; d[o + st] = z11 + z4; d[o + 7 * st] = z11 - z4;
                }
        }

        static void Bits(int v, out int code, out int size)
        {
            int a = v < 0 ? -v : v;
            size = 0; while (a > 0) { size++; a >>= 1; }
            code = v < 0 ? v - 1 : v;
        }

        static int Block(BitOut bo, float[] data, float[] f, int prevDc, Huff dc, Huff ac)
        {
            Fdct(data);
            var q = new int[64];
            for (int i = 0; i < 64; i++)
            {
                int z = ZigZag[i];
                float v = data[z] * f[z];
                q[i] = (int)Math.Round(v);
            }
            int diff = q[0] - prevDc, code, size;
            Bits(diff, out code, out size);
            bo.Put(dc.code[size], dc.size[size]);
            if (size > 0) bo.Put(code, size);
            int run = 0;
            for (int i = 1; i < 64; i++)
            {
                if (q[i] == 0) { run++; continue; }
                while (run > 15) { bo.Put(ac.code[0xF0], ac.size[0xF0]); run -= 16; }
                Bits(q[i], out code, out size);
                int sym = (run << 4) | size;
                bo.Put(ac.code[sym], ac.size[sym]);
                bo.Put(code, size);
                run = 0;
            }
            if (run > 0) bo.Put(ac.code[0], ac.size[0]);
            return q[0];
        }
    }
}
