# Voice Cleaner — User Guide

## 1. Starting the app

**Mac:** double‑click **`start.command`**. A Terminal window opens and the app appears in your browser at **http://127.0.0.1:7860**. Keep that window open while you use the app, and close it to quit.

**Android:** open Termux and type `vc`. Chrome opens the app. First‑time setup is in section 2.

Tap **?** in the top bar at any time to open this guide.

### Install it as an app

- **Android (Chrome):** with the app open, tap **⋮ → Add to home screen → Install**. Voice Cleaner gets its own icon and opens full screen, without the browser bar.
- **Mac or PC (Chrome or Edge):** click the install icon at the right of the address bar.

The installed app still needs the server running: on Android, run `vc` in Termux first. If you open it while the server is off, it shows a reminder with a **Reload** button.

## 2. Setting it up on Android

Voice Cleaner runs entirely on the phone inside **Termux**, a Linux terminal app.

1. Install **Termux** from [F‑Droid](https://f-droid.org/packages/com.termux/) or its [GitHub releases](https://github.com/termux/termux-app/releases). The Play Store version is outdated.
2. In Termux, copy and run these one at a time:
   ```bash
   pkg install -y git git-lfs
   ```
   ```bash
   git clone https://github.com/jabez4jc/voice-cleaner.git
   ```
   ```bash
   bash voice-cleaner/install-android.sh
   ```
   The first install compiles a few packages on the phone. It takes **20–40 minutes**, so keep the phone plugged in with the screen on.
3. Start the app with `vc`. To reach your files, run `termux-setup-storage` once and allow access. Then use the upload box, which opens Android's file picker.

On a phone, start with **Standard** mode. Phones have no GPU support here, so everything runs on the processor: expect it to be much slower than on a computer, and **Studio** slowest of all, so try a short clip first. `vc` keeps the phone awake while it works.

## 3. Cleaning a file in four steps

1. **Add files** in step 1: drop them in, or tap the box to pick them. You can add several at once, and they're processed one after another.
2. Pick a **Mode**, a **Music and songs** option and a **Tuning**. The table below covers the common cases.
3. Under **Save audio as**, pick the file type for audio files (see below). Then tap **✨ Enhance**. On a phone the button stays at the bottom of the screen as you scroll.
4. Compare the result with the **Before** and **After** players. The players show the first file of the batch. Then download from **Download cleaned files**.

While it works, short notes pop up when Voice Cleaner makes an automatic decision about a file. For example: "Used the left channel only: it is 9 dB cleaner than the other" or "Lowered noise reduction to 85%: at 100% the speech recognizer found the words getting blurry".

| Your file | Mode | Music and songs | Even out | Tuning |
|---|---|---|---|---|
| Talking only, some background noise | Standard | No music | off | Auto (or a preset) |
| Muffled, echoey or phone‑quality voice | Studio | No music | off | Auto |
| Talking over background music you want gone | Standard | Remove music | off | Auto |
| Talking + music + songs (event, vlog, wedding, church) | Standard | Keep music | on | **Auto — mixed speech & music** |
| Recording that will be mixed under music later | Standard | No music | off | Voiceover |

Video files come back as video. The picture isn't re‑encoded, so quality and sync are identical. Audio files are saved in the format you pick:

| Save audio as | Size for 1 minute | Use it for |
|---|---|---|
| **WAV** | about 5.8 MB | Editing further, maximum compatibility |
| **FLAC** | about 2.0 MB | Archiving: lossless like WAV, a third of the size |
| **MP3** (192 kbps) | about 1.4 MB | Sharing, podcasts, any player |
| **Opus** (96 kbps) | about 0.6 MB | Smallest files, messaging apps, web |

### Automatic decisions

- **Stereo channels.** If a recording has two different mics, one on each side (for example a lapel mic on one side and the camera mic on the other), Voice Cleaner uses only the cleaner side when it's clearly cleaner. It does the same when one side is polarity‑flipped, because mixing the two would cancel the sound. Normal stereo is mixed as usual. To choose yourself, use **Stereo channels** in Manual.
- **Self‑tuning (Auto tuning only).** Three models listen to the speech and set it up for each file. This adds about a minute per file. With Keep music, only the speech is scored and changed, so music and singing keep their own tone. Notes show what was chosen.
  - **Noise‑reduction strength.** A listening‑score model (DNSMOS) rates 100, 85 and 70 % on up to eight 9‑second stretches of speech and picks the best.
  - **Words stay clear.** A speech recognizer (Whisper) writes down what is said in up to six 30‑second stretches of the uncleaned voice. It then checks how clearly each strength still carries those same words. If strong cleaning blurs them, as when "hope" starts to sound like "fall", Auto steps the strength down.
  - **Natural tone.** Auto compares the voice with the standard spectrum of normal speech and builds an EQ that fills a hollow midrange and trims boom and shrillness, at gentle, medium or full strength. A tone‑quality model (NISQA) rates how natural each version sounds and keeps the best. A stronger one has to win clearly. This fixes the boxy "speaking into a cup" sound of a camera mic in a hall, as well as muffled voices.
  - Studio mode uses the tone step only.
  - The score predicts what listeners would say, but it doesn't replace them, so trust your ears if they disagree.
  - If a model isn't installed, its step is skipped. Without the tone model, the gentle tone correction is used.
  - Presets and Manual use the **Clarity** and **Noise reduction** sliders instead.

## 4. Mode

| Mode | What it does | Speed |
|---|---|---|
| **Standard — fast** | Removes noise, hum, hiss, wind, traffic and keyboard sounds while keeping the real voice. Natural results on most recordings. | About 10× faster than real time |
| **Studio — rebuilds voice** | Generative: removes noise, then regenerates the voice with studio clarity. Fixes echo and muffled or thin mics. It can slightly change the voice's character. | About 1.5× the audio length |

Try Standard first. Use Studio when the voice itself sounds bad, not just the background.

## 5. Music and songs

| Option | Use it when |
|---|---|
| **No music** | The file is speech only. This is the fastest option. |
| **Remove music** | You want only the voice: music, songs and backing tracks are removed. |
| **Keep music** | The file mixes speech with music or songs and you want to keep them. |

In **Keep music** mode:

- The voice is split from the music and cleaned on its own. The music is added back at its original level, which you can change with **Music level** in Manual.
- **Singing gets a light touch.** Full noise removal would treat singing as noise, so wherever music is playing the vocals get a capped noise cut and are raised back to their own level. Congregation noise drops about 6 dB and the singing stays full.
- **Noise isn't allowed back in through the music track.** A sound‑event model trained on millions of labelled clips listens for music, about once a second. The music track only plays where it hears music, so it opens when a song starts, not before. Camera clicks, cable rubs, mic‑handling and volume‑knob noise during talking are muted.

- **Remove camera and tripod clicks during songs** (optional, off by default). Tick it if you hear clicks from someone adjusting the camera or tripod while a song plays. It finds clicks that are far sharper than anything in the music, and repairs only the 50 ms around each one, so the rest of the song isn't touched. A note says how many it repaired.

## 6. Even out speech and music levels

Tick this when the talking is much quieter than the songs, which is common when one camera records both. Quiet talking is raised and loud songs are lowered so everything plays at a similar volume.

- The leveler works over sections of a few seconds, so it never pumps between words.
- It ignores pauses, so room noise isn't boosted.

In Manual, **Leveling strength** sets how far it goes: 100% evens fully, 50% goes halfway.

## 7. Tuning

| Tuning | What it does |
|---|---|
| **Auto** | Recommended settings: noise removal and tone tuned per file by listening and speech‑recognition models, 70 Hz rumble cut, −16 LUFS loudness, −1.5 dB peak ceiling. |
| **Auto — mixed speech & music** | One click for mixed files. It sets Keep music, turns on Even out and adds light compression so speech, music and songs sit together. |
| **Podcast** | Warm and clear, moderate compression, −16 LUFS. |
| **YouTube** | Brighter and more compressed, so it's louder and punchier: −14 LUFS. |
| **Voiceover** | Warmer and tighter, −18 LUFS with extra headroom for mixing under music or video. |
| **Manual** | Set everything yourself. |

Choosing a preset opens the settings panel already filled in, and you can still change anything. Choosing a preset again resets the panel to that preset.

## 8. Manual controls

### Noise
| Control | Range | Default | Notes |
|---|---|---|---|
| Noise reduction | 0–100 % | 100 | Lower it if the voice starts to sound processed. Standard mode only. |
| Max noise reduction | 6–100 dB | 100 (no limit) | 20–40 dB leaves a little room tone for a more natural sound. Standard mode only. |
| Music level | 0–150 % | 100 | With Keep music: 100 = as in the original. |
| Stereo channels | Auto / Mix both / Left / Right | Auto | Auto uses only the cleaner side when the two mics differ. |

### Tone
| Control | Range | Default | Notes |
|---|---|---|---|
| Rumble cut | 0–200 Hz | 70 | Removes low thumps, traffic and handling rumble. 0 turns it off. |
| Warmth | −6 to +6 dB | 0 | Bass around 150 Hz. |
| Clarity | −6 to +6 dB | 0 | Presence around 4 kHz. Helps the voice cut through. |
| De‑ess | 0–100 % | 0 | Tames harsh "s" sounds. |

### Volume
| Control | Range | Default | Notes |
|---|---|---|---|
| Compression | 0–100 % | 0 | Evens out loud and quiet words. |
| Normalize loudness | on/off | on | Turn off to keep the original level. |
| Loudness target | −24 to −12 LUFS | −16 | Podcasts −16, YouTube −14, broadcast −23. |
| Leveling strength | 0–100 % | 100 | Used only when Even out is ticked. |
| Output gain | −12 to +12 dB | 0 | Extra boost or cut after everything else. |
| Peak ceiling | −6 to 0 dB | −1.5 | True‑peak limit, so nothing ever clips. |

### Studio mode
These controls are active only in Studio mode.

| Control | Range | Default | Notes |
|---|---|---|---|
| Quality steps | 16–128 | 32 | Higher is cleaner but slower. |
| Denoise before rebuilding | 0–100 % | 90 | Lower it for clean but muffled recordings. |
| Variation | 0–100 % | 50 | Lower stays closer to the original voice. |

## 9. Tips

- **Voice sounds robotic or watery:** lower Noise reduction to 70–80% or set Max noise reduction to 25 dB.
- **Too much bass or boom:** raise Rumble cut to 100–120 Hz or lower Warmth.
- **Voice sounds dull:** add +2 dB Clarity.
- **Sibilance is sharp after enhancing:** De‑ess 30–50%.
- **Music too loud under talking (Keep music):** Music level 60–80%.
- **Long files:** a 10‑minute 1080p video in mixed mode takes about 1.5–2 minutes on an Apple Silicon Mac. Memory use stays flat on hour‑long files.

## 10. Command line

```bash
.venv/bin/python enhance.py "my video.mp4" ./out standard
```
```bash
.venv/bin/python enhance.py interview.wav ./out standard flac
```

The command line uses Auto settings with No music. The last argument picks the audio format: wav (default), flac, mp3 or opus. Automatic decisions are printed after the file name. For other settings, use the app.

## 11. Troubleshooting

| Problem | Fix |
|---|---|
| "Install ffmpeg first" | Run `brew install ffmpeg`. |
| macOS says `start.command` can't be opened | Right‑click it and choose **Open** once. |
| Models are tiny text files / "invalid load key" | Git LFS wasn't installed when you cloned. Run `git lfs install` and then `git lfs pull` in the folder. |
| Browser doesn't open | Go to http://127.0.0.1:7860 yourself. |
| Android: no "Install" option in Chrome | Open the app at http://127.0.0.1:7860 exactly. Chrome only installs apps from `localhost`/`127.0.0.1` or an HTTPS address. |
| Android: the installed app says "isn't running" | Open Termux, run `vc`, then tap **Reload**. |
| Android: processing stops when the screen turns off | Keep Termux in the notification shade. `vc` holds a wake lock; also exclude Termux from battery optimization in Android settings. |
| Android: install script fails while compiling | Run `pkg upgrade` and then run the script again. It picks up where it stopped. |
| A file shows a warning and is skipped | It has no audio track or is damaged. The other files in the batch still run. |

## 12. Known limits

- A click that lands exactly on a word in a speech section isn't repaired.
- Handling noise during a song stays in, though the music mostly covers it. **Remove camera and tripod clicks during songs** fixes sharp clicks only: a soft knock or a slow creak blends into the music and stays.
- In Keep music, a music sting shorter than about 2 seconds inside a speech section may be muted, and a song can start up to about a second late or early.
- A pause of a few seconds between songs is treated as no music, so anything in the music track there is muted.
- On a file that is all music, the quietest passages can be dipped. Use No music or Remove music for those.
- Studio mode is generative and may slightly change the character of a voice.
