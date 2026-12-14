# Nahyan's guide: phone line (Exotel) and voice (Bhashini)

Written 13 December 2026. Submission is **15 December**.

## The picture in three lines

- **Exotel** is the phone line: it catches the missed call, calls the farmer back and reads the key presses.
- **Bhashini** is the voice: it makes the Kannada, Hindi and English audio files in advance. It is never used during a call.
- The **phone simulator already works**. If either of these is late, we still submit with the simulator.

## Rules

1. Send keys and passwords to Darshan **privately**. Never in a group chat, GitHub or a screenshot.
2. Spend no money. Stop and ask Darshan before paying for anything.
3. Test only with our own team phones, and ask each owner first.
4. If a screen looks different from this guide, send Darshan a screenshot (hide keys first).

---

## Part A: Exotel

### A1. Wait for the reply about credits (13 to 14 December)

- [ ] Check email and spam this evening and again tomorrow morning.
- [ ] Credits granted: use the **old account** and go to A3.
- [ ] No reply by **14 December, 12 noon**: go to A2.

### A2. New account (only if there is no reply)

- [ ] Read Exotel's trial terms first. A second trial for the same team may be against them, and the old account's negative
      balance does not go away. If unsure, ask Exotel support.
- [ ] Sign up with real details. Do not use made-up names or documents.
- [ ] Complete the KYC steps it asks for.
- [ ] Note the trial's credit, expiry date and trial phone number (ExoPhone). Trials are short, so do the tests soon after.

### A3. Collect five values and send them to Darshan privately

- [ ] `EXOTEL_SID` (account ID)
- [ ] `EXOTEL_API_KEY`
- [ ] `EXOTEL_API_TOKEN`
- [ ] `EXOPHONE` (the Exotel phone number)
- [ ] The API address shown next to the keys (`api.exotel.com` or `api.in.exotel.com`)

The keys are in the dashboard's API settings. The sixth value, `EXOTEL_APP_ID`, comes from step A5.

### A4. Verify the test phones

- [ ] Add each team phone to the trial's verified (whitelisted) numbers and enter the OTP. One must be a button phone.
- [ ] Send Darshan the list of numbers. The system will be limited to dialling only these.

### A5. Build the call flow

**Wait for Darshan first.** He starts the server and a public web address, then privately sends you the exact links
(`missed`, `gather`, `digits`).

- [ ] In **App Bazaar**, create a flow named `annadata-ivr` (on the old account, edit the existing one).
- [ ] Add a **Gather** step followed by a **Passthru** step. Make **12 such pairs**, in one straight chain.
- [ ] Gather number `k` uses the `gather?step=k` link as its dynamic URL (k = 1 to 12).
- [ ] Passthru number `k` uses the `digits?step=k` link.
- [ ] Connect every Passthru's **failure** branch to **Hangup**.
- [ ] Save. Send Darshan the flow's App ID.
- [ ] On the ExoPhone, set the missed-call webhook to the `missed` link (method POST).

### A6. Test with a button phone (with Darshan on call)

Darshan switches real calls on just before the test and off after it.

| # | Do this | It passes when |
|---|---|---|
| 1 | Give a missed call | The call is rejected and you get a call back |
| 2 | Choose language, agree, press 1 for ragi, type a quantity and `#`, a price and `#`, press 1 | The listing appears on the buyer screen |
| 3 | Press a wrong key | The question repeats |
| 4 | Hang up halfway, give a missed call again | It says "welcome back" and continues |
| 5 | Press 8, then 0 | 8 repeats; 0 asks for a helper |
| 6 | Accept an offer (1, then 1) | The buyer screen shows a deal |
| 7 | Check the phone balance before and after a missed call | No money deducted |

- [ ] **The known problem:** calls used to end after a key press. If it happens, open the call in Exotel's call log and
      screenshot every step's result (which branch it took and the code number from our server). Send them to Darshan.
- [ ] Write the results, with date and time, in `docs/exotel_setup.md`. Write only what you really saw. Replace the old
      results there, which need to be re-checked.

"No mandi price is available today" is correct behaviour unless a price has been entered that day. It is not a bug.

---

## Part B: Bhashini

Approval is already given.

### B1. Get the three values

- [ ] Sign in to the Bhashini (ULCA) portal with the approved account.
- [ ] Open **My Profile**. Copy the **User ID** and create or copy the **ULCA API key**.
- [ ] Find the **Pipeline ID** for text-to-speech in the portal or its API documents. If you cannot find it, ask Bhashini
      support.
- [ ] Send Darshan privately: `BHASHINI_USER_ID`, `BHASHINI_API_KEY`, `BHASHINI_PIPELINE_ID`.

### B2. Check voices and terms

- [ ] Note which voices exist for Kannada, Hindi and English. Choose one per language.
- [ ] Get in writing: may we use the audio in a pilot, and later when we charge a fee? Keep the email.
- [ ] Try five lines and note whether they sound clear:
  - "Which crop do you want to sell?"
  - "Enter the quantity in quintals, then press hash."
  - "Ragi"
  - "Three thousand five hundred rupees per quintal."
  - "Press 1 to confirm, or 2 to cancel."

### B3. Wait for Darshan

Darshan adds Bhashini to the voice generator and makes the audio files. **This code is not written yet**; it needs your three
values first. Until then the current voices stay.

### B4. Native speaker check

- [ ] Ask one Kannada speaker and one Hindi speaker to help.
- [ ] Darshan gives you a spreadsheet of every line. They correct the wording and mark `yes` only for lines they approve.
- [ ] Send it back. After Darshan regenerates the audio, listen to it on a button phone and list any unclear words.

---

## Order of work

| When | You | Darshan |
|---|---|---|
| 13 December | A1, B1, B2 | Waits for your values |
| 14 December, morning | A2 only if no reply; A3, A4 | Starts the public address, sends you the links |
| 14 December, afternoon | A5, A6 | Watches the server logs and fixes problems |
| 14 December, evening | B4 if the audio is ready | Makes Bhashini audio |
| 15 December | Record a short video of a real call, only if A6 passed | Submits |

**If time runs out:** A6 tests 1 and 2 matter most. Bhashini can wait until after submission.

## What to report each evening

Send Darshan four lines: what is done, what failed (with screenshot), what you are waiting for, what you will do next.
