import { createCustomCommon, Mainnet, Hardfork } from "@ethereumjs/common"
import { createVM, runTx } from "@ethereumjs/vm"
import { createBlock } from "@ethereumjs/block"
import { createTxFromRLP } from "@ethereumjs/tx"
import { createAccount, createAddressFromString as address } from "@ethereumjs/util"
import { Transaction, Interface, getAddress, hexlify, getBytes, id } from "ethers"
import btc from "./build/MockBTC.json"
import usd from "./build/MockUSDC.json"
import settlement from "./build/CipherMeshBatchSettlementV2.json"
import verifier from "./build/Verifier.json"

export const artifacts = { btc, usd, settlement, verifier }
for (const a of Object.values(artifacts)) a.api = new Interface(a.abi)
export function requireThat(ok, msg) {
  if (!ok) throw Error(msg)
}
export const chainId = 31337

// Reconstruct every call from local ABI and bytecode. Replay accepts signatures,
// never arbitrary code, transaction targets, gas limits or calldata from a file.
export async function machine(now, owners, sign) {
  const common = createCustomCommon({ chainId }, Mainnet, { hardfork: Hardfork.Prague })
  const vm = await createVM({ common })
  for (const a of owners) await vm.stateManager.putAccount(address(a), createAccount({ balance: 10n ** 20n }))
  const block = createBlock(
    { header: { number: 1n, timestamp: BigInt(now), gasLimit: 50000000n, baseFeePerGas: 1n } },
    { common },
  )
  const receipts = []
  let trace = []
  const calls = []
  const selector = id("transferFrom(address,address,uint256)").slice(0, 10)
  vm.evm.events.on("beforeMessage", (message) => {
    const bytes = message.data
    calls.push(
      message.depth === 1 && hexlify(bytes.subarray(0, 4)) === selector
        ? { bytes, token: getAddress(message.to.toString()) }
        : null,
    )
  })
  vm.evm.events.on("afterMessage", (result) => {
    const call = calls.pop()
    if (!call) return
    const [from, to, amount] = artifacts.btc.api.decodeFunctionData("transferFrom", call.bytes)
    const ok =
      !result.execResult.exceptionError &&
      !!artifacts.btc.api.decodeFunctionResult("transferFrom", result.execResult.returnValue)[0]
    trace.push({ asset: call.token === btc.to ? "tBTC" : "tUSDC", from, to, amount: Number(amount), ok })
  })
  async function send(from, to, data, method, canFail = false) {
    const nonce = (await vm.stateManager.getAccount(address(from))).nonce
    const envelope = Transaction.from({
      type: 0,
      chainId,
      nonce: Number(nonce),
      gasPrice: 1000000000n,
      gasLimit: 12000000n,
      to,
      data,
    })
    envelope.signature = sign(from, envelope.unsignedHash)
    const tx = createTxFromRLP(getBytes(envelope.serialized), { common })
    trace = []
    const result = await runTx(vm, { block, tx })
    const { exceptionError, returnValue } = result.execResult
    let reason = null
    if (exceptionError) {
      for (const { api } of Object.values(artifacts)) {
        try {
          reason = api.parseError(hexlify(returnValue))?.name
          if (reason) break
        } catch {}
      }
      reason ||= exceptionError.error
      if (!canFail) throw Error(method + " / " + reason)
    }
    const logs = result.receipt.logs.map(([contract, topics, data]) => ({
      address: getAddress(hexlify(contract)),
      topics: topics.map((x) => hexlify(x)),
      data: hexlify(data),
    }))
    const report = {
      method,
      from,
      to: to ?? getAddress(result.createdAddress.toString()),
      hash: envelope.hash,
      status: result.receipt.status,
      gas: Number(result.totalGasSpent),
      reason,
      logs,
      innerTransfers: trace.filter((c) => c.ok).length,
      trace,
    }
    receipts.push(report)
    return report
  }
  async function deploy(name, args) {
    const { api, bytecode } = artifacts[name]
    const { to } = await send(owners[0], null, bytecode + api.encodeDeploy(args).slice(2), "deploy:" + name)
    return {
      to,
      tx: (from, method, args, canFail) =>
        send(from, to, api.encodeFunctionData(method, args), method, canFail),
      async read(method, args = []) {
        const { execResult: r } = await vm.evm.runCall({
          block,
          to: address(to),
          data: getBytes(api.encodeFunctionData(method, args)),
          gasLimit: 5000000n,
          isStatic: true,
        })
        requireThat(!r.exceptionError, "VM read failed / " + method)
        return api.decodeFunctionResult(method, r.returnValue)[0]
      },
    }
  }
  const btc = await deploy("btc", [owners[0], 10n ** 14n])
  const usd = await deploy("usd", [owners[0], 10n ** 18n])
  const house = await deploy("settlement", [owners[0], btc.to, usd.to, owners[1]])
  const gate = await deploy("verifier", [])
  async function snapshot(accounts) {
    const balances = []
    for (const account of [...accounts, house.to]) {
      const row = { account }
      for (const [key, token] of [
        ["btc", btc],
        ["usd", usd],
      ]) {
        row[key] = Number(await token.read("balanceOf", [account]))
        row[key + "Allowance"] = Number(await token.read("allowance", [account, house.to]))
      }
      balances.push(row)
    }
    return balances
  }
  return { btc, usd, house, gate, snapshot, receipts }
}
