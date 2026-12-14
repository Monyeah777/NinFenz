# 演示签名者（demo signers）
> 最后更新：2026-12-14（复核）

**这不是作者身份，是用于演示「馆藏条目签名锚」全链的**一次性**密钥对**——私钥不入库
（在本地 `.rivet/scratch/nf_demo_ssh/`），此处只公布**公钥与 allowed_signers**。
NF-1 当前挂的是 **hmac-sha256 锚**（`key_id 4136abe42f85c7a9`），该密钥不在公开仓；读者侧
验证器对锚面 **fail-closed**：缺 `--key-file` 即判「anchor 不可校验」，整条 exit 1。

```bash
# 读者侧独立验证（缺密钥时 anchor 面 fail-closed，exit 1）
python scripts/nf_verify.py --entry NF-1 --ssh-allowed-signers protocol/demo_signers/allowed_signers
# 若本地持有同一 hmac 密钥（不在公开仓）
python scripts/nf_verify.py --entry NF-1 --key-file .rivet/scratch/nf_demo_hmac.key
# 仓库侧同语义校验（缺密钥只 WARN，exit 0）
python scripts/nf.py library verify --ssh-allowed-signers protocol/demo_signers/allowed_signers --ssh-identity nf-demo@local
```

**生产使用**：作者应以**自己的密钥**重签并公布对应公钥：
`python scripts/nf.py library attest <编号> --ssh-key <你的私钥> --ssh-identity <你的身份>`
（或改用 `--key-file` 的 hmac 级）。演示锚只证明「机制可跑通」，不构成任何身份背书。
>
> **复核（2026-12-14）**：`allowed_signers` 复核不变；NF-1 的锚已是 **hmac-sha256 锚**，而密钥不在公开仓
> → 读者侧 `nf_verify` 在 anchor 面 **fail-closed**：缺 `--key-file` 时 exit 1「anchor 不可校验」；
> 这仍**不构成「端到端签名验证通过」**。仓库侧 `nf library verify` 只记 WARN（缺密钥无法校验，不冒充通过）。

## 现状对照（2026-12-14 · 以实跑与 `allowed_signers` 实读为准）

| 面 | 当前口径 | 复核方式 |
|---|---|---|
| `allowed_signers` | **1 条**：`nf-demo@local` · `ssh-ed25519` · 与第三列身份同名 | 文件实读 |
| NF-1 锚状态 | **已挂 hmac 锚**（`hmac-sha256` / `key_id 4136abe42f85c7a9`）；公开仓无密钥 | `library/RECEIPTS.json` + `nf_verify.py` 实跑 |
| 两条命令的结论 | 读者侧 `nf_verify` **exit 1**（anchor fail-closed，真实性未验）；仓库侧 `library verify` **exit 0 + WARN=3** | 实跑输出 |
| 私钥位置 | 本地 `.rivet/scratch/nf_demo_ssh/`（**不入库**；fresh clone 没有它属预期） | 目录约定 |
| 生产口径 | 作者用自己的密钥重签并公布公钥；演示锚**不构成身份背书** | 本文末段 |

**一句话**：演示锚证明「这条链能跑」，不证明「这条已经被作者签名」；公开仓缺 hmac 密钥时，读者侧按 fail-closed 拒绝。

## 复现与引用口径

```bash
python scripts/nf_verify.py --entry NF-1 --ssh-allowed-signers protocol/demo_signers/allowed_signers
python scripts/nf.py library verify --ssh-allowed-signers protocol/demo_signers/allowed_signers --ssh-identity nf-demo@local
python scripts/nf_verify.py --entry NF-1 --key-file <本地同一 hmac 密钥>   # 持有密钥时才可校 anchor
```

- 引用本页时：`allowed_signers` 是**允许清单**，不是签名；「缺密钥 fail-closed」与「锚不匹配」是两种状态，前者按未通过处理、后者红。
