const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

// 180 CSS pixels at Retina scale, with room for the animation. At 384px an
// RGBA texture uses 576 KiB, compared with 16 MiB for a 2048px source frame.
module.exports = function petTexture(source) {
  const edge = 384;
  if (Math.max(source.readUInt32BE(16), source.readUInt32BE(20)) <= edge) {
    return source;
  }
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'coco-texture-'));
  const output = path.join(scratch, 'frame.png');
  try {
    execFileSync('/usr/bin/sips', [
      '--resampleHeightWidthMax', String(edge), this.resourcePath, '--out', output,
    ]);
    return fs.readFileSync(output);
  } finally {
    fs.rmSync(scratch, { recursive: true, force: true });
  }
};
module.exports.raw = true;
