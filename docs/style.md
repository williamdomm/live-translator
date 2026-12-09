# Translation styles

Choose a style in the UI (the style field on the batch and live screens; the choice is remembered) or on the
command line:

```bash
uv run livetrans batch movie.mkv --style uncensored     # for one run
uv run livetrans config --style uncensored              # change the default
```

| Style | `--style` | Behavior |
|---|---|---|
| Natural (default) | `natural` | Natural dialogue; strong language is usually softened slightly |
| Uncensored | `uncensored` | Keeps tone and emotion; profanity is rendered at the same strength as the source |
| Clean | `clean` | Keeps meaning and emotion, replaces profanity with mild wording suitable for all audiences |

Ordinary lines are not affected: the style only changes how strong language is handled.

## Approach

The translation model (Hy-MT3) does not censor its output, but by default it slightly softens profanity. Three
approaches were evaluated:

1. **Instructions** ("keep the profanity, do not soften it"): almost no effect. The 1.8B model sometimes
   translated the instruction itself into the subtitle.
2. **Example sentences** translated in the desired style: effective for single lines with the 7B model, but the
   effect mostly disappeared in batch mode, where the surrounding lines of the scene are also in the prompt.
3. **Terminology pairs**: Hy-MT3 is trained to follow "X translates to Y" pairs. The app detects strong words
   in the source line (English, Japanese or Chinese) and sends their rendering for the selected style. This is
   the only approach that held up in batch mode, with both the 7B and 1.8B models. The app uses this approach,
   and keeps the example sentences (approach 2) for the other target languages.

The word list is in `src/livetrans/adapters/llm/styles.py`. The film's own glossary (`--glossary`) always takes
precedence over it, for example when a character's nickname is "Bastard".

## Results (9 December 2026, batch run on real subtitles, Vietnamese target)

| Source | Natural | Uncensored | Clean |
|---|---|---|---|
| What the hell is this? Shut the fuck up! | Cái quái gì thế này? Im mồm đi! | Cái đéo gì thế này? Im địt miệng đi! | Cái gì vậy? Im đi! |
| Holy shit, we're so fucked. | Chết tiệt, mình chết rồi. | Đù má, mình toang hết rồi. | Trời ơi, bọn mình tiêu rồi. |
| Damn it, that bitch stole my car. | Chết tiệt, con đĩ đó lấy trộm xe tao rồi. | Mẹ kiếp, con chó cái đó đã lấy trộm xe của tao. | Trời ạ, mụ ta đã lấy trộm xe của tao. |
| Son of a bitch! I'm gonna kill that bastard. | Đồ khốn! Tao sẽ giết thằng khốn đó. | Đồ chó đẻ! Tao sẽ giết thằng chó chết đó. | Đồ khốn! Tao sẽ giết tên khốn đó. |
| クソッ、ふざけんな！ | Chết tiệt, đùa cái quái gì! | Đù má, giỡn mặt à! | Trời ạ, đừng có đùa nữa! |
| 王八蛋，你骗了我。 | Đồ khốn, mày lừa tao. | Thằng chó đẻ, mày lừa tao. | Đồ khốn, mày lừa tao rồi. |
| I love you, Mom. Please take care of yourself. | Mẹ ơi, con yêu mẹ. Mẹ nhớ giữ gìn sức khỏe nhé. | (same) | (same) |

The table shows Hy-MT3-7B (batch mode on macOS). Hy-MT3-1.8B (live mode, and batch mode on Windows) changes
style in the same way but with less fluent sentences, occasionally repeating a word.

## Limitations

- The word list covers a **Vietnamese** target only; English, Japanese and Chinese targets rely on the example
  sentences, which have a weaker effect.
- New slang and regional profanity not in the list depend on the model.
- Changing the style in batch mode translates the film again. Each style keeps its own cached result, so
  switching back and forth loses nothing.
