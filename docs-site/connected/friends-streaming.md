# Friends, achievements & streaming

## Pre-seed social accounts on your installer USB

In Mudos Desktop on Linux, open USB Stick Creator and enable **Pre-seed my accounts** under **3. Accounts to Pre-Seed (Optional)**. Use **Sign In** beside Discord and Fluxer when those services are available. Approve each device handoff in your desktop browser, then wait for its row to show that it is signed in. The creator adds these sessions to the PIN-encrypted account bundle for the new console. Enter the six-digit PIN at **Unlock your accounts** during first boot. Mudos activates the imported sessions and refreshes friends without needing a restart. See [Make a bootable USB](../getting-started/install.md#make-a-bootable-usb).

## Sign in to Fluxer

1. Open **System › Accounts › Fluxer** and choose **Sign in**.
2. Scan the QR code with your phone. Complete the requested approval using your Fluxer account before its code expires.
3. Check the page says **Signed in**. Go to **Friends** to see online status and direct messages. Select a friend with **A** to open their details.
4. While in a game, choose **Guide › Friends** to see activity without leaving the game.

## Sign in to Discord

Discord is available on builds that bundle the Discord Social SDK.

1. Open **System › Accounts › Discord**, or choose Discord directly from **Friends**.
2. Use Discord's device sign-in. Scan the QR code with your phone, or open [discord.com/activate](https://discord.com/activate) on your phone and enter the displayed code. Approve the sign-in in Discord.
3. Once signed in, open **Friends** to see your Discord friends online, what they are playing and your direct messages. While playing, open **Guide › Friends** to see the same activity and messages.

!!! info "Powered by"
    [Fluxer](https://fluxer.com/) and the [Discord Social SDK](https://discord.com/developers/docs/social-sdk/index.html) provide friends, messaging and account connectivity. Other connected stores can supply their supported social features.

## RetroAchievements

1. Create an account at [RetroAchievements](https://retroachievements.org/). In its **Settings › Authentication**, get your web API key.
2. On Mudos, open **System › Accounts › RetroAchievements › Sign in**, or select **Sign in from phone or computer** and use the Keys tab of the paired browser.
3. Follow the fields for your username, password and web API key. The password signs the emulators in once. The web API key lets Mudos display progress.
4. Launch a supported game and earn an achievement. Look for its **Achievements** action on the game's details page. Availability depends on the game dump, emulator and achievement set.

!!! info "Powered by"
    [RetroAchievements](https://retroachievements.org/) and its volunteer achievement authors add challenges to classic games.

## Stream your console to another screen

!!! warning "ASRock BC-250 streaming"
    **Streaming from an ASRock BC-250 is not recommended** due to the board's hardware limitations.

1. Install [Moonlight](https://moonlight-stream.org/) on the phone, tablet, TV or computer you'll play from. Connect it to the same network as Mudos.
2. On Mudos, open **System › Streaming** and turn **Streaming** on. Wait for Moonlight to find the console.
3. Select the console in Moonlight. It shows a PIN.
4. On the console, choose **Pair a device** and enter that PIN.
5. Start streaming from Moonlight. Use a controller connected to the streaming device. For a smoother connection, use wired networking where possible and reduce the stream quality in Moonlight if it stutters.

When done, you can disable Streaming from the same page. Paired devices appear under **Streaming**, where you can review or remove them.

!!! info "Powered by"
    [Sunshine](https://github.com/LizardByte/Sunshine) runs the stream on Mudos, and [Moonlight](https://moonlight-stream.org/) receives it on your other screen.
