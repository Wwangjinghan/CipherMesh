// Development ceremony only. Never use these parameters for real assets.
import { execFileSync } from "node:child_process"
import { randomBytes, createHash } from "node:crypto"
import fs from "node:fs"
import solc from "solc"
const entropy = () => "-e=" + randomBytes(64).toString("hex")
const run = (script, ...args) => execFileSync(process.execPath, [script, ...args], { stdio: "inherit" })
fs.mkdirSync("build", { recursive: true })
// solc includes source hashes in its metadata. Normalize the three repo files
// to the line endings used for the filmed receipt, regardless of checkout OS.
const names = ["MockBTC", "MockUSDC", "CipherMeshBatchSettlementV2"]
const sources = Object.fromEntries(
  names.map((name) => [
    name + ".sol",
    {
      content: fs.readFileSync("../contracts/src/" + name + ".sol", "utf8").replace(/\r?\n/g, "\r\n"),
    },
  ]),
)
const compiled = JSON.parse(
  solc.compile(
    JSON.stringify({
      language: "Solidity",
      sources,
      settings: {
        optimizer: { enabled: true, runs: 200 },
        viaIR: true,
        evmVersion: "prague",
        metadata: { bytecodeHash: "ipfs", appendCBOR: true },
        outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } },
      },
    }),
    { import: (name) => ({ contents: fs.readFileSync("node_modules/" + name, "utf8") }) },
  ),
)
if (!compiled.contracts) throw Error(JSON.stringify(compiled.errors))
for (const name of names) {
  const artifact = compiled.contracts[name + ".sol"][name]
  fs.writeFileSync(
    "build/" + name + ".json",
    JSON.stringify({ abi: artifact.abi, bytecode: "0x" + artifact.evm.bytecode.object }),
  )
}
// circom2 on Windows can spin when the WASM output directory already exists.
const out = fs.mkdtempSync("build/circuit-")
run(
  "node_modules/circom2/cli.js",
  "Budget.circom",
  "--r1cs",
  "--wasm",
  "--O2",
  "-l",
  "node_modules",
  "-o",
  out,
)
fs.copyFileSync(out + "/Budget.r1cs", "build/Budget.r1cs")
fs.mkdirSync("build/Budget_js", { recursive: true })
fs.copyFileSync(out + "/Budget_js/Budget.wasm", "build/Budget_js/Budget.wasm")
process.chdir("build")
const snark = (...args) => run("../node_modules/snarkjs/build/cli.cjs", ...args)
if (process.argv.includes("--fresh")) {
  snark("powersoftau", "new", "bn128", "10", "zero.ptau")
  snark("powersoftau", "contribute", "zero.ptau", "one.ptau", entropy())
  snark("powersoftau", "prepare", "phase2", "one.ptau", "ready.ptau")
  snark("groth16", "setup", "Budget.r1cs", "ready.ptau", "initial.zkey")
  snark("zkey", "contribute", "initial.zkey", "budget.zkey", entropy())
} else {
  const sha = (path) => createHash("sha256").update(fs.readFileSync(path)).digest("hex")
  if (sha("Budget.r1cs") !== "e7fe1bd6201f6e5175566c8391d987a78175f6e6ee5230e3e810d99ce9ea76fa")
    throw Error("Circuit differs from the sample. Use --fresh for a new development setup.")
  if (sha("../parameters/budget.zkey") !== "7755e127e7ffee616aa7c641a2bbd26a12b6743128ee8fc6a2c6ea9c38617062")
    throw Error("Unexpected proving key")
  fs.copyFileSync("../parameters/budget.zkey", "budget.zkey")
}
snark("zkey", "export", "verificationkey", "budget.zkey", "vk.json")
snark("zkey", "export", "solidityverifier", "budget.zkey", "Verifier.sol")
const content = fs.readFileSync("Verifier.sol", "utf8")
const output = JSON.parse(
  solc.compile(
    JSON.stringify({
      language: "Solidity",
      sources: { "Verifier.sol": { content } },
      settings: {
        evmVersion: "prague",
        optimizer: { enabled: true, runs: 200 },
        outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } },
      },
    }),
  ),
)
if (!output.contracts) throw Error(JSON.stringify(output.errors))
const verifier = output.contracts["Verifier.sol"].Groth16Verifier
fs.writeFileSync(
  "Verifier.json",
  JSON.stringify({ abi: verifier.abi, bytecode: "0x" + verifier.evm.bytecode.object }),
)
