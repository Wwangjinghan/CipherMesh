param(
    [ValidateSet("approval", "conflict", "prompt-injection", "recovery")]
    [string]$Scenario = "approval",
    [ValidateSet("fixture", "ezkl")]
    [string]$Proof = "fixture",
    [int]$Seed = 17
)

$ErrorActionPreference = "Stop"
$profileName = if ($Proof -eq "ezkl") { "demo-real-zk" } else { "demo-offline" }
python -m src.cli --profile $profileName agent-demo `
    --scenario $Scenario `
    --proof $Proof `
    --seed $Seed
