# Install BrOS from a USB drive

Already using BrOS? Open **Toggles → Updates** or run `bro update check`, then `bro update` when ready. [Read about signed updates](UPDATES.md).

**Full Send erases one entire internal drive.** That includes its operating system, recovery tools, games and personal files. You can’t keep Windows on that drive by making free space. To keep Windows, use a separate internal drive you can erase. Stop if Windows needs startup files on that drive.

## Before you download

- Use a PC with a 64-bit Intel or AMD processor and UEFI startup. Hardware support varies. Your chosen drive must be idle during setup. The installer looks for a writable internal drive of at least **32 GiB** (about 34.4 GB). A drive sold as 32 GB falls short. Allow extra room for your apps and files.
- Check that you can open files from a separate backup. Have recovery media and any disk recovery keys, including BitLocker keys, available away from the PC. Write down the intended drive’s model, size and contents. Disconnect backups and spare external drives.
- You can prepare the USB on Windows, macOS or Linux. Use a reliable connection, a private folder on a local drive that can store large files, and a USB stick you can erase. Check the actual capacity against the image size on the release. Plug the PC into power.

## 1. Find the installer and save its numbers

Start at the [BrOS repository](https://github.com/bros-workshop/bros-updates). Under **Releases**, look for **BrOS USB installer** with a tag starting with `installer-`. **If no published installer has matching verification details, stop here.** Skip desktop releases, **Source code (zip)**, preview ISOs and older test images.

Use the official page at `github.com/bros-workshop/bros-updates`. Open the release’s **signed record** link. On the page at `api.github.com/repos/bros-workshop/bros-updates/git/tags/`, check that the tag, image name, size, checksums and USB fingerprint in the `message` field match the release. Save those numbers on another device or paper. Stop on any difference.

This first check relies on the official GitHub account. A matching checksum catches download errors. For independent confirmation of the publisher, compare against release details from a trusted person who verified the signature, or use [the signing key check](#check-the-publishers-signature) below.

## 2. Download and join the parts

Make an empty folder on a local drive with enough free space. Avoid cloud-synced folders. On Windows, open that folder in File Explorer, type `powershell` in its address bar and press Enter. On Mac or Linux, open Terminal, type `cd` followed by a space, drag the folder into the window and press Return.

**Windows or manual download on any system.** Allow space for twice the image size. Under **Assets**, download every numbered part from the same release into the folder. Keep the names unchanged. Copy the **Join by hand** command for your system from that release. It joins the parts in order. No separate app or script policy change is needed. Go to step 3 after it finishes.

**Optional downloader.** Allow space for the image plus 1 GiB. Download just the helper for your system. On Windows use this route only if your computer already allows PowerShell scripts.

| System | Helper check | After a match |
| --- | --- | --- |
| Windows PowerShell 5.1 or later | `(Get-FileHash .\Get-BrOS.ps1 -Algorithm SHA256).Hash` | `.\Get-BrOS.ps1` |
| Mac | `shasum -a 256 get-bros.sh` | `bash get-bros.sh` |
| Linux | `sha256sum get-bros.sh` | `bash get-bros.sh` |

Compare all 64 letters and digits with the **helper SHA-256** for that filename. Uppercase and lowercase match. Only then use the last column. The helper downloads, joins and checks the numbered parts. If the connection drops, run the same verified helper again in the same folder. Wait for **Verified**. Never write a `.partial` file.

If your system blocks the helper or the folder doesn’t support it, use the manual method in a fresh folder.

## 3. Check the image and write the USB

Check the finished `.img` in its folder with the commands on the release. Both the **byte count** and the **image SHA-256** must match. If anything differs, stop and get a fresh copy. A part, a helper and the whole image each have different checksums.

**Writing the image erases the USB stick.** Insert only the stick you intend to erase. In a trusted disk image writer with verification, choose the complete `.img`, select the USB by model and capacity, and check both again before starting. Copying the file onto a formatted stick won’t work. Wait for verification to finish successfully. Decline any prompt to format or repair the stick, then eject it safely.

## 4. Start from the USB

Insert the stick in the destination PC. At power-on, open its one-time boot menu (often **F12**, **Esc** or **F8**) and choose the UEFI USB entry. Keep existing firmware keys and settings. If Secure Boot is already off, skip both certificate steps.

With Secure Boot on, the blue key manager may ask you twice during setup. The first certificate trusts the installer. The second trusts the system this PC creates. If a trusted key is already enrolled and startup proceeds, leave it in place.

1. If you see **Verification failed (0x1A) Security Violation** on the verified USB, press **Enter**. When **Perform MOK management** starts counting down, press any key. Use the arrows and **Enter**.
2. Choose **Enroll key from disk → BROS-START → BROS.CER → View key 0**.
3. Compare **every pair** in the fingerprint with the **USB certificate** in your saved release details. Letter case, spaces and colons can differ. A copy on the stick alone isn’t enough. If anything differs or you can’t see the full value, stop. Only on a match, press **Enter**, then choose **Continue → Yes → Reboot**.
4. Leave the stick in and choose the USB again if needed.

On some Acer Nitro 5 laptops, **Security Boot Fail** appears before the blue screen. Check the **F12 Boot Menu** setting under **F2** at startup and confirm you picked the verified UEFI USB. If it still fails, record the exact message and stop. Don’t add a firmware trust exception, clear keys or disable signature checks.

## 5. Choose the drive

1. At **Welcome to BrOS**, check the hardware and Secure Boot status. Bigger text, high contrast and less motion are available. Wi-Fi is optional. Check the time zone, the date and the time, or choose **Set it from the internet**, and test the keyboard with sample characters before setting passwords.
2. Match the drive by **model, capacity and contents**. Read the partition list. If two drives look alike, a drive is missing or a hardware check fails, stop. Don’t switch to a protected drive just to continue.
3. Choose **Full Send** only for a drive you intend to erase completely. **Replace Windows** also erases Windows recovery tools. If the installer offers to keep or resume old files or games, stop and recheck the image.
4. Type the displayed model or confirmation phrase as requested. Confirm your backup. If you choose **Encrypt BrOS with LUKS2**, save the disk unlock passphrase somewhere safe outside this PC. You’ll need it at startup. Your login password can’t replace it.
5. Set up your account. The login password also authorizes administrative changes. On the final review, check the drive, what will be erased, what will stay and whether encryption is on.

**Last chance to back out.** Before confirming, you can shut down, remove the USB and start your old system. To erase and install, hold the install button or **Enter** for **1.6 seconds**. Keep power and the USB connected through **Sent.**

## 6. Start the installed system

With Secure Boot on, **photograph the full BROS-PC.CER fingerprint on the completion screen before restarting**. It belongs to this installation. If it’s missing or cut off, keep the session open and get help.

Choose **Restart into BrOS**. Remove the stick when the screen goes dark. Start the internal BrOS entry. With Secure Boot on, if the blue screen appears, enter key management as before.

1. Choose **Enroll key from disk → BROSBOOT → BROS-PC.CER → View key 0**. Look for the named volume and scroll past the other files.
2. Compare the full fingerprint with **your photograph from this installation**. The USB fingerprint won’t match. If the value is missing or different, stop. Only on a match, press **Enter** and choose **Continue → Yes → Reboot**.

Unlock the disk if prompted. Give BrOS time to prepare the desktop before login. Sign in to open Welcome. For future releases, use **Toggles → Updates**.

BrOS starts right away from then on. To choose Spare BrOS or an earlier copy, tap **Escape** as the PC starts. The startup menu also comes up by itself after a start that didn’t reach the desktop, and on a PC that has Windows too.

## If installation stops

- **While installing**, keep the live session open. Save `/run/bros-install-last.log` before powering down. Record the exact error. Keep passwords, recovery keys and identifying details out of public reports.
- **After erasure**, starting from the USB again won’t restore files. If startup fails, keep the USB for recovery and ask for help before trying another erase. Desktop setup logs are under `/var/log/bros-install/` on the installed drive. You may need to reinstall or restore from your backup.

## Check the publisher’s signature

For an independent check, get the signing fingerprint from a BrOS maintainer you know or from a previously verified release. Compare it with the one here before using the commands below. The release key fingerprint is `SHA256:p+Oq1wmk2O2q7QEQlfxt47inRU8NRDkmRlkiPbUaVnA`. It verifies downloads and updates. The blue startup screen uses different keys.

With recent Git and OpenSSH, open a terminal in a new empty folder. Run this in Bash, Git Bash or Terminal to save the public key and display its fingerprint. Stop if it differs from the fingerprint you verified.

```sh
printf '%s\n' 'bros namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKiTNZiynu5HGwgZc5DM58gZyRaTeANaygXyXs6VJj/R' > allowed_signers
awk '{print $3, $4}' allowed_signers > release.pub
ssh-keygen -lf release.pub
```

Replace `VERSION` below with the complete version printed on your installer release.

```sh
tag=installer-VERSION
git init --bare verification.git
git -C verification.git fetch --depth=1 --filter=tree:0 --no-tags https://github.com/bros-workshop/bros-updates.git "refs/tags/$tag:refs/tags/$tag"
git -C verification.git -c gpg.format=ssh -c gpg.ssh.allowedSignersFile="$PWD/allowed_signers" verify-tag --verbose "$tag"
```

Look for **Good "git" signature for bros**, the expected key fingerprint and the exact installer tag. Compare the signed image and helper checksums, size and USB certificate fingerprint with your saved values. Stop if a check fails or anything differs.
