/**
 * tests/parity_harness.mjs — runs the FRONTEND maths over fixed vectors and
 * prints the results as JSON, so `test_frontend_backend_parity.py` can
 * compare them against the Python implementations.
 *
 * The pose and facial formulas exist in two runtimes because the browser
 * needs them at frame rate and the backend needs them for anything that
 * reaches a session. Two implementations of one formula is a drift risk with
 * no natural alarm: the panel would keep showing confident numbers that
 * quietly disagreed with what the model was fed. This harness makes the
 * disagreement fail a test instead.
 *
 * Bundled with esbuild (already a Vite dependency) so the TypeScript runs
 * without adding a toolchain.
 */
import { pathToFileURL } from "node:url";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { createRequire } from "node:module";
import path from "node:path";

const FRONTEND = path.resolve(process.argv[2]);
const VECTORS = JSON.parse(process.argv[3]);

// esbuild lives in frontend/node_modules, but this file lives in
// backend/tests — Node resolves bare imports relative to the FILE, not the
// working directory, so it has to be required against the frontend package.
const requireFromFrontend = createRequire(path.join(FRONTEND, "package.json"));
const { build } = requireFromFrontend("esbuild");

const dir = mkdtempSync(path.join(tmpdir(), "crn-parity-"));
const entry = path.join(dir, "entry.ts");

writeFileSync(
  entry,
  `
  export { computeFacialChannel, gazeOnCamera, headAnglesFromMatrix } from ${JSON.stringify(
    path.join(FRONTEND, "src/lib/faceMath.ts")
  )};
  export { computePoseComponents, combinePoseComponents, createPoseNormalizers } from ${JSON.stringify(
    path.join(FRONTEND, "src/lib/poseMath.ts")
  )};
  `
);

const out = path.join(dir, "bundle.mjs");
await build({
  entryPoints: [entry],
  bundle: true,
  format: "esm",
  platform: "node",
  outfile: out,
  logLevel: "silent",
});

const mod = await import(pathToFileURL(out).href);

const results = { facial: [], gaze: [], pose: [] };

for (const v of VECTORS.facial) {
  const c = mod.computeFacialChannel(v.blendshapes, null, null, v.weights);
  results.facial.push({
    smile: c.smile,
    eyeOpenness: c.eyeOpenness,
    facialTension: c.facialTension,
    components: c.components,
  });
}

for (const g of VECTORS.gaze) {
  results.gaze.push(mod.gazeOnCamera(g.yaw, g.pitch, g.cone));
}

for (const p of VECTORS.pose) {
  results.pose.push(mod.combinePoseComponents(p.components, p.weights));
}

console.log(JSON.stringify(results));
rmSync(dir, { recursive: true, force: true });
