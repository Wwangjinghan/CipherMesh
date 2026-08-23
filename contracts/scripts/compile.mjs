import fs from "node:fs";
import path from "node:path";
import solc from "solc";

const root = path.resolve(import.meta.dirname, "..");
const sourceDir = path.join(root, "src");
const outputDir = path.join(root, "artifacts");
const sources = Object.fromEntries(
  fs.readdirSync(sourceDir).filter((name) => name.endsWith(".sol")).map((name) => [name, {
    content: fs.readFileSync(path.join(sourceDir, name), "utf8"),
  }]),
);
const input = {
  language: "Solidity",
  sources,
  settings: {
    optimizer: { enabled: true, runs: 200 },
    viaIR: true,
    evmVersion: "prague",
    metadata: { bytecodeHash: "ipfs", appendCBOR: true },
    outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } },
  },
};
function findImports(importPath) {
  const candidate = path.join(root, "node_modules", importPath);
  return fs.existsSync(candidate) ? { contents: fs.readFileSync(candidate, "utf8") } : { error: `Missing ${importPath}` };
}
const output = JSON.parse(solc.compile(JSON.stringify(input), { import: findImports }));
const errors = (output.errors ?? []).filter((item) => item.severity === "error");
if (errors.length) throw new Error(errors.map((item) => item.formattedMessage).join("\n"));
fs.mkdirSync(outputDir, { recursive: true });
for (const [sourceName, contracts] of Object.entries(output.contracts)) {
  if (!sourceName.endsWith(".sol") || sourceName.startsWith("@")) continue;
  for (const [name, artifact] of Object.entries(contracts)) {
    fs.writeFileSync(path.join(outputDir, `${name}.json`), JSON.stringify({
      contractName: name,
      compiler: solc.version(),
      abi: artifact.abi,
      bytecode: `0x${artifact.evm.bytecode.object}`,
    }, null, 2));
  }
}
console.log(`Compiled ${Object.keys(sources).length} CipherMesh contracts with ${solc.version()}`);
