# InkTab deck v1 · .itd

One registered rectangle, one shift. Little-endian 32-byte header. No padding between sections.

| Byte offset | Type | Value |
| --- | --- | --- |
| 0 | ASCII[4] | `ITD1` |
| 4, 8 | uint32 each | width W, height H, each 1…4096, W × H ≤ 4,194,304 |
| 12, 16 | uint32 each | zero-based parent origin X, Y. X + W and Y + H ≤ 2,147,483,647 |
| 20 | int8 | sign +1 or −1 (255), as supplied to the sampler |
| 21 | int8 | shift in {−6, −4, −2, 0, 2, 4, 6}. Use 0 for the central stack |
| 22 | uint8 | 17 |
| 23 | uint8 | 0 reserved |
| 24 | uint32 | number of supported sites |
| 28 | uint32 | CRC-32/ISO-HDLC (IEEE, zlib.crc32) of bytes [0,28) followed by [32,end), omitting the checksum itself |

At byte 32 store W × H **support bytes**, 0 or 1. Follow with **17 stored uint8 planes** in the sampler’s original depth order, plane 0 first. Every plane and the mask use row-major indexing `i = row * W + column`, X right, Y down. File length exactly `32 + 18 * W * H`. Support equals 1 if and only if any stored sample at that site is nonzero. Unsupported means no nonzero sample in this stack. Never encode missing input as zero.

Plane d = 0…16 is offset `d − 8 + shift` along the signed normal, or `sign × (d − 8 + shift)` along the original mesh normal. The desktop sampler trilinearly interpolates CT values and rounds them to bytes. The writer stores the 17 planes in order without further resampling, rotation, blending, contrast adjustment or normalization. No detector output is stored. For the same source, registration, sign and shift, overlapping rectangles must agree on all 17 stored bytes and the support byte at each shared site. This format carries no identifiers or physical units. The checksum detects accidental changes only.
