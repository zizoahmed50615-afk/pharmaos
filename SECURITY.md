# Security notes

Facts about keys and secrets that a person grepping the history will land on. Each entry says what was there, whether it was a secret, and what it means for a build.

## `1dfa6b0b` — a development vendor public key on `page/home-scored`

If you are grepping for `1dfa6b0b`, this is what you found.

- **What it is:** an Ed25519 **public** key PEM, with `VENDOR_KID = "1dfa6b0b"`, added to `VENDOR_LICENSE_PUBLIC_KEYS` in `apps/api/src/pharmaos_api/licensing/vendor_key.py`. No private key material was ever committed, in that file or anywhere else in the repository.
- **Why it existed:** a capture device needed a licence, the tree's trust set is empty by design, and the lane that made the frames generated a keypair with `pharmaos_license_cli.cli init`, baked the public half, and signed one throwaway licence for its own device. It was committed by accident with `git add -A`.
- **Where it is:** exactly one commit's tree, `c734d9548`. It is absent from the base it was cut from (`245f561`) and absent from the branch tip (`4997c9630`, "do not carry a development vendor key on this branch").
- **Was it ever a secret?** No. It is a public half; the private half was generated on that lane's box, never committed, and no longer exists. `1dfa6b0b` is not one of the repository's two development kids (`2b5c2c97`, `5d94b0e5` in `apps/api/devtools/dev_keys.py`).
- **What it means for a build:** a build from `c734d9548` would verify licences signed by that key. A build from any later commit, and from the branch tip, would not: the map is empty and `VENDOR_KID` is `""`, which is the documented pre-launch state in which no licence parses. Nothing needs rotating, because no vendor keypair has ever been generated.
- **Why it was not rewritten away:** a squash would remove a public key from history and leave the next grep returning nothing, which reads as "it was never there". An explained history is safer than a rewritten one.

The rule this produced is in `CONTRACT.md`: a commit that removes a secret is not a commit that never carried it. Check the tip and the history separately, say whether the material was the secret or only its public half, and leave the squash decision to the owner of the branch.
