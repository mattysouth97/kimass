# Capability → Requirement Mapping

How the `/propose` skill matches slides from the company deck (`deck.json`) to sections the RFP requires (`required_sections`).

## The mapping pass

For each `required_section` in the RFP:

1. **Keyword index**: build a bag-of-words from `title + required_content` (with Korean tokens, no stemming).
2. **Score every slide**: for each slide in `deck.json`, score it on:
   - Title overlap (weight 3×)
   - Bullet overlap (weight 2×)
   - Notes overlap (weight 1×)
3. **Threshold**: keep slides with score ≥ 2. Drop the rest.
4. **Rank**: top 3 slides per section become the primary evidence; remaining qualifying slides go into a "supporting" list.
5. **Gap detection**: if a required section ends up with zero matched slides, flag it as a `capability_gap` and surface it in the intake gap-filling step so the analyst can supply the missing content.

## Example

Given an RFP section `{"title": "기술 제안 - BEMS 자동제어", "required_content": "BEMS 자동제어 시스템의 기술 구성안"}`:

- Slide 5 (`title: "BEMS 플랫폼 아키텍처", bullets: ["자동제어반", "모니터링 대시보드"]`) scores 3+2+2 = 7 → primary.
- Slide 9 (`title: "에너지 분석 기능"`) scores 2 → supporting.
- Slide 12 (`title: "회사 연혁"`) scores 0 → dropped.

## Citation rule

Every sentence in the drafted proposal that originates from a slide **must** carry `[src: deck#slide-N]` pointing at a specific slide index. When a sentence synthesizes multiple slides, cite them all: `[src: deck#slide-5] [src: deck#slide-9]`.

Sentences about the sector / market that come from the reference PDF cite `[src: reference#p-N]` using the page index.

Sentences that restate or commit to a requirement from the tender cite `[src: tender#line-N]`.

Sentences the analyst supplied via the gap-filling step cite `[src: intake]`.

## What NOT to do

- **Do not** pad sections with irrelevant slides just to hit a page limit. If a `required_section` has thin evidence, flag it as a capability gap instead.
- **Do not** invent numbers, certifications, or past-project names. The draft prompt is explicitly allowed to say "TBD — analyst confirms" for quantities that the sources don't contain.
- **Do not** merge two different slides' claims into a single sentence without citing both.

## How this stays compatible with future L1 verification

Every `[src: …]` token is a hook. When the L0/L1 engine arrives, the verifier can:

- Re-open the source artifact
- Locate the cited slide / line / page
- Evaluate whether the drafted sentence is supported by that location
- Flag fabrications or misattributions

Designing the citation grammar now (before verification exists) means the L1 verifier will drop in cleanly, without rewriting the draft layer.
