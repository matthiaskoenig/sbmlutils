import {build} from "esbuild";
import {readFile, writeFile} from "node:fs/promises";
import {dirname, join, relative, resolve} from "node:path";
import {fileURLToPath} from "node:url";

const root = dirname(fileURLToPath(import.meta.url));
const target = resolve(process.argv[2]);
const {metafile} = await build({
  absWorkingDir: root,
  entryPoints: ["editor.mjs"],
  outfile: join(target, "editor.mjs"),
  format: "esm",
  minify: true,
  bundle: true,
  metafile: true,
});

// Keep the licences with the bundle, including transitive dependencies.
const notices = new Map();
for (const path of Object.keys(metafile.inputs)) {
  if (!path.startsWith("node_modules/")) continue;
  let dir = dirname(join(root, path));
  while (dir !== root) {
    try {
      const license = await readFile(join(dir, "LICENSE"), "utf8");
      notices.set(relative(join(root, "node_modules"), dir), license);
      break;
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
      dir = dirname(dir);
    }
  }
  if (dir === root) throw new Error(`Missing license for ${path}`);
}
await writeFile(join(target, "editor-licenses.txt"),
  [...notices].map(([name, text]) => `${name}\n\n${text}`).join("\n"));
