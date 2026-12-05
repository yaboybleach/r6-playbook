// Files the installer needs that aren't in the repo: Tesseract's English data (eng.traineddata,
// from an installed Tesseract, as tools/build.py takes it for the desktop edition) and the HUD model.
// Run by the build scripts (npm run stage).
const fs = require("fs");
const path = require("path");

const out = path.join(__dirname, "..", "build-res", "tessdata");
const from = [process.env.R6PB_TESSDATA, path.join(__dirname, "..", "..", "r6playbook", "bin", "tesseract", "tessdata"), "C:/Program Files/Tesseract-OCR/tessdata"]
  .filter(Boolean)
  .map((d) => path.join(d, "eng.traineddata"))
  .find((f) => fs.existsSync(f));
if (!from) {
  console.error("eng.traineddata not found: install Tesseract (UB Mannheim build) or set R6PB_TESSDATA");
  process.exit(1);
}
fs.mkdirSync(out, { recursive: true });
fs.copyFileSync(from, path.join(out, "eng.traineddata"));
const model = path.join(__dirname, "..", "..", "r6playbook", "models", "hud.onnx");
if (!fs.existsSync(model)) {
  console.error("r6playbook/models/hud.onnx is missing (it isn't in the repo: copy it from the training PC)");
  process.exit(1);
}
console.log(`staged: ${from}`);
