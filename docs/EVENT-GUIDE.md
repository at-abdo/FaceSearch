# Event photos: how to use them

You take photos at a wedding, a party or a conference. Each guest scans a QR code, takes a selfie, and sees only the photos they are in.
The photos stay on your computer. See also [how guests are protected](EVENT-SECURITY.md).

## What you need

- Lqani on your computer (Windows, Mac or Linux). The web version doesn't have events.
- A good internet connection, above all to **send** (upload). Your computer must stay on during the whole event.
- A [Tailscale](https://tailscale.com/download) account. It gives your computer a secure address that guests can reach.

## Only the first time: prepare Tailscale

1. Install [Tailscale](https://tailscale.com/download), create your account, and sign in on this computer.
2. In Lqani, open an event (see below). The page says **Tailscale needs your agreement**.
3. Click **Open the Tailscale page**, sign in with **the same account**, and allow **Funnel**. If it also asks to turn on HTTPS certificates, accept.
4. Come back to Lqani. After a moment, the page shows **Online** and the QR code.

The address shows your computer's name in Tailscale, for example `my-pc.tail1234.ts.net`, and secure addresses are listed in public records. If the name is personal, change it in Tailscale **before** step 3.

## Before the event

1. Put the photos of the event in **a folder of their own**. It can be empty for now.
2. In Lqani, open **Event** in the menu on the left.
3. Write the name of the event. Guests see it.
4. Choose the folder, and when the event closes by itself (4 hours to 7 days).
5. Click **Test on this computer**, then **Open the guest page**, to see what guests will see.
6. Close the test, then click **Open to the guests**.
7. Click **Print the QR code**, or **Copy the link** to send it.
8. **Try it with your own phone**, with Wi-Fi turned off.

Tell the guests that face recognition is used, and let anyone say no. A face is sensitive personal data: read [Before an event](EVENT-SECURITY.md#before-an-event).

## During the event

- Copy your new photos into the folder. Lqani reads them by itself, and guests see theirs after a moment.
- The **Right now** box shows the guests connected, the selfies taken, and how many photos are ready.
- **What each guest received** shows the time, the guest's face cut out of one of your photos, and the photos found for them. Selfies are never kept, so you can't see them. A guest who finishes leaves the list.
- **Videos** in the folder are read too, after the photos. It can take several minutes for each one. Guests don't receive the whole video, which is too big to send: they receive up to 3 pictures from it, at the moments when they appear.
- **Photos ready** shows every photo that guests can find, and how many guests received it. *No face* means that nobody can find that photo.
- **Selfies without a result** says why some selfies failed, for example *no face found*.
- **How strict the matching is** has two settings. You can change them while the event is open:
  - **Likeness with the selfie**, normally 55%. If a guest received photos of someone else, move it towards *Strict* (60 or 65%). If photos are missing, move it towards *Loose*.
  - **Faces to look at**, normally all. *Medium and big faces* makes fewer mistakes, but guests no longer see the photos where they are far away.
- Try it before the event: take a few selfies, and look at **What each guest received**.
- Keep Lqani open. Stop the computer from sleeping when you close its lid.

## What the guest does

1. Scan the QR code and open the link. There is no app to install and no account.
2. Agree, then take a selfie, alone and in good light.
3. See their photos, open them, and save them.
4. Tap **Finish and erase my face data** at the end.

The guest page is in English, French and Arabic.

## After the event

Click **Close the event**. The address stops answering at once, and Lqani forgets the guests' faces. Photos that guests saved stay on their phones.

- **Same event again tomorrow?** Open it with the same name and folder: the printed QR code still works.
- **Another client?** Use another name and another folder: the QR code changes by itself.
- **The QR code went to the wrong person?** Click **Replace the QR code**. The old one stops working at once.

## If something doesn't work

| Problem | What to do |
|---|---|
| **Open to the guests** can't be clicked | Write a name, choose a folder, and check that Tailscale is installed |
| "Tailscale needs your agreement" doesn't go away | Allow Funnel with the same account as on this computer. Click the Tailscale icon to see which one it is |
| "Guests can't connect" | Check the internet and that Tailscale is connected, then close the event and open it again |
| The guest sees "The photographer's computer can't be reached" | Check that the computer is on, not asleep, connected, and that Lqani is open |
| "This link is no longer valid" | The QR code was replaced: scan the new one |
| The camera doesn't open | Open the link in Safari or Chrome, not inside another app, and allow the camera |
| A guest has no photos, or some are missing | Try another selfie in better light, without sunglasses. Events are strict on purpose, so side faces and small faces can be missed |
| Photos open slowly | Your internet sends slowly: use a cable or a better connection |
