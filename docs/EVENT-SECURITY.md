# Event photos: how guests are protected

To learn how to open an event, read [the guide](EVENT-GUIDE.md).

At an event, guests scan a QR code, take a selfie, and see only the photos they are in.
This page says what protects them, how each point is tested, and what is **not** protected.

"Proof" here means tests that anyone can read and run, not a promise. A separate automated (AI) review also looked for holes: it found 8, which were fixed, and each has a test where one was possible. No security company has checked this code.

## How it works

```
Guest's phone ── encrypted (https) ──> Tailscale ──> photographer's computer
                                       passes it on,    guest server (events.py)
                                       can't read it    compares the selfie, sends that guest's photos
```

1. The photographer chooses a folder and opens the event. Nothing is reachable before that.
2. The QR code holds the address and a secret key. The key is after the `#`, a part that browsers don't put in requests by themselves.
3. The selfie goes to the photographer's computer, is compared, and is thrown away. 128 numbers that describe the face stay in memory.
4. The guest receives only the photos where a face matches those numbers.

The photos are not stored online. Tailscale says that its relay servers [can't decrypt](https://tailscale.com/kb/1223/funnel) what goes through Funnel.

## What is tested

Each line is checked by [`tests/test_events.py`](../tests/test_events.py) before every release, on Windows, Linux and Mac.

| Protection | Test |
|---|---|
| A guest gets only the photos they are in | `test_each_guest_gets_only_their_photos`, `test_someone_who_is_in_no_photo_sees_nothing`, `test_how_alike_a_face_must_be`, `test_person_beside_the_guest_is_not_the_guest` |
| One wrong match doesn't bring all the photos of that person | `test_one_mistake_doesnt_bring_all_the_photos_of_someone_else` |
| A stricter setting takes photos back at once, and only the photographer can change it | `test_photographer_chooses_how_strict_it_is`, `test_stricter_setting_takes_photos_back_from_guests_already_here` |
| From a video, a guest gets only pictures of the moments when they appear, never the video | `test_videos_give_pictures_of_the_right_person_only` |
| A guest can't open another guest's photo, even with its address | `test_photo_of_another_guest_is_refused`, `test_a_request_hidden_in_another` |
| A photo replaced by another one with the same name is not sent to the wrong guest | `test_photo_replaced_by_someone_else` |
| Answers don't reveal other photos, names or folders | `test_answers_say_nothing_about_the_other_photos`, `test_errors_say_nothing` |
| Nothing works without the key of the QR code | `test_wrong_or_missing_key` |
| Keys can't be guessed (128 and 256 random bits) | `test_secrets_are_long_and_random` |
| "Replace the QR code" locks everyone out at once | `test_new_qr_code_locks_everyone_out`, `test_new_qr_code_during_a_selfie` |
| The QR code of one event doesn't open another one (another name or another folder; otherwise use "Replace the QR code") | `test_another_event_has_another_key` |
| The event closes by itself, and never opens again alone | `test_event_closes_by_itself`, `test_closes_on_time_while_photos_are_being_read`, `test_never_opens_again_without_the_photographer` |
| Closing stops the server and forgets the guests | `test_close_stops_the_server_and_forgets_the_guests` |
| Selfies and guests' face data are never written to the disk | `test_selfie_and_face_data_are_never_written` |
| The photographer sees which photos each guest received, but never a selfie. The guest page says so | `test_photographer_sees_the_results_but_no_selfie` |
| Guests can't see the photographer's list | `test_guests_cant_see_the_results` |
| "Erase my face data" works, and idle guests are forgotten after 45 minutes | `test_leave_erases_the_guest`, `test_guest_who_does_nothing_is_forgotten` |
| Place, camera and other hidden details are removed from photos | `test_hidden_details_are_removed` |
| The rest of Lqani and other files are out of reach | `test_the_app_and_other_files_are_out_of_reach`, `test_link_to_a_file_outside_the_folder` |
| The server itself listens only on the photographer's computer | `test_only_this_computer_can_reach_the_server` |
| Another website can't act for a guest | `test_another_website_cant_act_for_a_guest`, `test_headers` |
| The guest page loads nothing from other sites and saves nothing on the phone, except a session cookie until the guest leaves or the event ends | `test_page_has_no_outside_code` |
| Fake, huge or strange requests are refused | `test_bad_selfies`, `test_huge_pictures`, `test_strange_requests`, `test_too_many_selfies`, `test_too_many_connections`, `test_slow_requests_are_cut`, `test_blocking_without_the_key`, `test_selfie_made_to_block_the_computer` |

To run them:

```powershell
python -m unittest discover -s tests -p "test_events.py"
```

## What is not protected

- **Someone else's picture.** A person who has the QR code can show a photo of somebody and see that person's photos. The page asks for the camera, but no web page can be sure that a live person is in front of it. Give the QR code only to guests.
- **The photographer sees the results.** While the event is open, they see which photos each guest received, and a face cut out of their own photo. The guest page says it before the selfie. A guest who finishes leaves the list, and closing the event erases it.
- **Mistakes.** Face recognition can confuse people, above all close relatives and children. Events are stricter than normal searches. The photographer chooses how strict, from 0.45 to 0.70 (normally 0.55), and can leave small faces out. Measured on private albums, using faces of the photos in place of selfies:

  | Album | Setting | Photos of the person found | Photos without them, per guest |
  |---|---|---|---|
  | 2,287 photos and videos | 0.50 | 69% | 0.8 |
  | | **0.55** | 67% | 0.4 |
  | | 0.60 | 60% | 0.2 |
  | | 0.65 | 38% | 0.03 |
  | 112 photos | **0.55** | 84% | 0 |

  An earlier rule (0.45, never in a release) looked good on small albums, but gave about 55 photos of other people to each guest in the big one: one wrong match brought all the photos of that person. Now a face that is not enough like the selfie must look like two photos already recognized for sure, and not like the people beside the guest in them. Real selfies have not been measured, and a guest can still receive a photo of someone else.
- **Group photos.** Everyone in a photo is visible to each guest who is in it.
- **Saved photos.** Once a guest saves a photo, closing the event doesn't take it back.
- **The photographer's computer.** Anyone who can use it can open the photos.
- **The address is public.** It shows the names of the computer and of the Tailscale network. Without the key, it shows only an empty page.
- **Face data of the event's photos.** As with every folder that Lqani reads, a hidden file in the folder (`.facesearch_cache.npz`) keeps numbers that describe the faces in the photos, without names. Closing the event doesn't delete it. "Erase all face data" on the Privacy page does.
- **A crash on Mac or Linux.** If Lqani itself crashes, guests get nothing more, but the empty Tailscale address may stay on until Tailscale is stopped. On Windows it is closed too.
- **Heavy attacks.** One person with the QR code and some technical knowledge can make the event slow, or unreachable for a while. That gives no access to other people's photos. If it happens, replace the QR code.

## Before an event

- Tell the guests that face recognition is used, and what for. Someone who doesn't want it must be able to say no, and to ask you for their photos in another way.
- For children, ask the parents.
- A face used to recognize someone is sensitive personal data in many countries. In Morocco, law 09-08 and the [CNDP](https://www.cndp.ma) apply; in the European Union, the GDPR. Check what you must do, for example declare it or ask for an authorization, before you offer this as a service. This page is not legal advice.

## Report a security problem

Please don't publish the details. Open an [issue](https://github.com/at-abdo/Lqani/issues) that says only that you found a security problem, and the developer will ask you how to talk in private.
