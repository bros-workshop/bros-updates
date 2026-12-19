# BrOS package plan

This is a proposal. The [factory inventory](../installer/factory/target-packages.txt) lists 19 names containing `cachyos`. The [current builder](../installer/factory/package-list.py) already excludes the first three. The inventory records versions, not repository origins. It also includes the CachyOS hardware detector and the two boot tools listed below. Keep the signed package set intact until each replacement passes upgrade and rollback tests.

| Package | What it provides and whether BrOS needs it | Proposed action, safest visible changes first |
|---|---|---|
| cachyos-hello | Welcome window, setup shortcuts and autostart. Welcome covers first run. | Drop after checking existing accounts. |
| cachyos-packageinstaller | Graphical package selection. BrOS Apps covers ordinary installs. | Drop after checking app links. |
| cachyos-kernel-manager | Kernel selection and builds. BrOS releases select tested kernels. | Drop after confirming a recovery kernel is available. |
| cachyos-wallpapers | Desktop backgrounds. Decks provide defaults. | Replace with ours. Preserve pictures people selected. |
| cachyos-plymouth-bootanimation | Plymouth theme assets. Drop In supplies the BrOS theme. | Replace with ours after rebuilding and checking initramfs. |
| cachyos-micro-settings | Defaults for the Micro editor. Optional. | Drop after checking existing editor preferences. |
| cachyos-fish-config | Fish startup defaults, aliases and prompt setup. Lingo needs working interactive shells. | Replace with ours. Test plain terminals and completions. |
| cachyos-zsh-config | Zsh startup and prompt integration. Optional for Zsh users. | Replace with ours. Preserve personal startup files. |
| cachyos-ananicy-rules | Process priority rules for ananicy-cpp. Tuning is optional. | Fork after comparing responsiveness and power under load. |
| cachyos-settings | System and account defaults. Some affect the session and performance. | Replace with ours after auditing every installed file and service. |
| cachyos-hooks | Package transaction scripts including OS branding. Some maintenance still matters. | Replace with ours after mapping triggers and testing interrupted updates. |
| chwd | Hardware detection and driver profile selection. Driver coverage matters. | Fork after testing integrated, discrete and hybrid graphics. |
| cachyos-snapper-support | Snapper configuration and integration defaults. Recovery needs working snapshots. | Replace with ours after restoring a real snapshot. |
| limine-mkinitcpio-hook | Rebuilds boot images and maintains menu entries. Required. | Fork with Boot Lineup. Verify kernel upgrades and signed boot. |
| limine-snapper-sync | Saves matching boot images and builds the snapshot menu. Required. | Fork with Boot Lineup. Test rollback and a full boot partition. |
| linux-cachyos | Kernel and modules. Required. | Fork only with continuous security maintenance, reproducible builds, signing, driver rebuilds and hardware testing. |
| linux-cachyos-headers | Matching kernel build files for external modules. Required for DKMS builds. | Fork with the kernel. Publish matching headers and test NVIDIA on each release. |
| cachyos-rate-mirrors | Scheduled mirror selection. Fixed releases do not need ranking. | Drop when no setup path requests it. |
| cachyos-v3-mirrorlist | Optimized x86-64-v3 repository addresses. Optional. | Drop after checking enabled repositories and CPU compatibility. |
| cachyos-v4-mirrorlist | Optimized x86-64-v4 repository addresses. Optional. | Drop after the same checks on v4 machines. |
| cachyos-mirrorlist | General repository addresses. The factory still uses them. | Replace with ours once BrOS hosts signed indexes, archived payloads, mirrors and offline recovery media. Budget storage and bandwidth. |
| cachyos-keyring | Trusted signing keys and revocations. Needed for upstream signatures. | Replace with ours last. Fund key custody, rotation, emergency revocation, package verification and a signed transition for offline machines. |
