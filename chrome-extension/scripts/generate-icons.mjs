/**
 * Generates PNG icons for the Chrome extension using pure Node.js (no dependencies).
 * Run from chrome-extension/: node scripts/generate-icons.mjs
 */

import { writeFileSync, mkdirSync } from 'fs';
import { resolve, dirname } from 'path';
import { fileURLToPath } from 'url';
import { deflateSync } from 'zlib';

const __dirname = dirname(fileURLToPath(import.meta.url));
const outDir = resolve(__dirname, '..', 'public');
mkdirSync(outDir, { recursive: true });

// CRC32 lookup table
const crcTable = new Uint32Array(256);
for (let i = 0; i < 256; i++) {
  let c = i;
  for (let j = 0; j < 8; j++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  crcTable[i] = c;
}
function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function uint32BE(n) {
  const b = Buffer.alloc(4);
  b.writeUInt32BE(n, 0);
  return b;
}

function chunk(type, data) {
  const typeBytes = Buffer.from(type, 'ascii');
  const crc = crc32(Buffer.concat([typeBytes, data]));
  return Buffer.concat([uint32BE(data.length), typeBytes, data, uint32BE(crc)]);
}

/**
 * Encode a solid rounded-rect "T" icon as PNG.
 * color: [r, g, b] background, textColor: [r, g, b]
 */
function makePng(size, bgColor, textColor) {
  // Create RGBA pixel buffer
  const pixels = Buffer.alloc(size * size * 4);

  // Draw rounded rectangle background
  const radius = Math.round(size * 0.2);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const idx = (y * size + x) * 4;
      // Check if inside rounded rect
      const inCornerTL = x < radius && y < radius;
      const inCornerTR = x >= size - radius && y < radius;
      const inCornerBL = x < radius && y >= size - radius;
      const inCornerBR = x >= size - radius && y >= size - radius;

      let inside = true;
      if (inCornerTL) inside = Math.hypot(x - radius, y - radius) <= radius;
      else if (inCornerTR) inside = Math.hypot(x - (size - radius - 1), y - radius) <= radius;
      else if (inCornerBL) inside = Math.hypot(x - radius, y - (size - radius - 1)) <= radius;
      else if (inCornerBR) inside = Math.hypot(x - (size - radius - 1), y - (size - radius - 1)) <= radius;

      if (inside) {
        pixels[idx] = bgColor[0];
        pixels[idx + 1] = bgColor[1];
        pixels[idx + 2] = bgColor[2];
        pixels[idx + 3] = 255;
      } else {
        pixels[idx + 3] = 0; // transparent
      }
    }
  }

  // Draw letter "T" in the center
  const fontScale = size / 48;
  const barH = Math.round(3 * fontScale);
  const stemW = Math.round(3 * fontScale);
  const letterW = Math.round(22 * fontScale);
  const letterH = Math.round(22 * fontScale);
  const ox = Math.round((size - letterW) / 2);
  const oy = Math.round((size - letterH) / 2);

  function setPixel(x, y) {
    if (x < 0 || x >= size || y < 0 || y >= size) return;
    const idx = (y * size + x) * 4;
    if (pixels[idx + 3] === 0) return; // skip transparent bg
    pixels[idx] = textColor[0];
    pixels[idx + 1] = textColor[1];
    pixels[idx + 2] = textColor[2];
    pixels[idx + 3] = 255;
  }

  // Horizontal bar
  for (let x = ox; x < ox + letterW; x++)
    for (let y = oy; y < oy + barH; y++)
      setPixel(x, y);

  // Vertical stem
  const stemX = Math.round(ox + (letterW - stemW) / 2);
  for (let x = stemX; x < stemX + stemW; x++)
    for (let y = oy; y < oy + letterH; y++)
      setPixel(x, y);

  // Build PNG
  // IHDR
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);   // width
  ihdr.writeUInt32BE(size, 4);   // height
  ihdr[8] = 8;  // bit depth
  ihdr[9] = 6;  // color type: RGBA
  ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0;

  // IDAT: raw image data with filter bytes
  const rawRows = Buffer.alloc(size * (size * 4 + 1));
  for (let y = 0; y < size; y++) {
    rawRows[y * (size * 4 + 1)] = 0; // filter type: None
    pixels.copy(rawRows, y * (size * 4 + 1) + 1, y * size * 4, (y + 1) * size * 4);
  }
  const compressed = deflateSync(rawRows);

  const PNG_SIG = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);

  return Buffer.concat([
    PNG_SIG,
    chunk('IHDR', ihdr),
    chunk('IDAT', compressed),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

// Blue bg (#2563eb = 37,99,235), white text
const BG = [37, 99, 235];
const FG = [255, 255, 255];

for (const size of [16, 48, 128]) {
  const png = makePng(size, BG, FG);
  const out = resolve(outDir, `icon-${size}.png`);
  writeFileSync(out, png);
  console.log(`✓ Created public/icon-${size}.png (${size}×${size})`);
}

console.log('\nIcons generated. Run npm run build to include them in dist/.');
