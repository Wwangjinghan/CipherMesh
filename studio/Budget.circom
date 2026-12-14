pragma circom 2.1.6;

include "circomlib/circuits/poseidon.circom";
include "circomlib/circuits/bitify.circom";

// A desk commits to its per-batch quote notional ceiling. The quote amount
// (micro-tUSDC) and participant are public. The salt and ceiling stay local.
template Budget() {
    signal input ceiling;
    signal input salt;
    signal input amount;
    signal input desk;
    signal output commitment;
    component limit = Num2Bits(64);
    component used = Num2Bits(64);
    component left = Num2Bits(64);
    limit.in <== ceiling;
    used.in <== amount;
    left.in <== ceiling - amount;
    component policy = Poseidon(3);
    policy.inputs[0] <== desk;
    policy.inputs[1] <== ceiling;
    policy.inputs[2] <== salt;
    commitment <== policy.out;
}

component main {public [amount, desk]} = Budget();
