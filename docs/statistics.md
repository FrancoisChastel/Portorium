# Rule and control-group statistics

Portorium measures every rule version and every signal threshold against the random control
group: how often it flags, how often what it flags is irregular, how much more often than the
declarations that nothing sent to a stricter control (under the same check, the policy's random
control type), and how many irregular declarations it catches. Where random checks are not a
random sample, at any other control type, it says so instead of giving a figure. Every figure
comes with its interval, the counts it rests on, the response rate of the group it was drawn from,
the method that gave it and the `as_of` it was computed for. Nothing combines two rules or two
signals into one score (design rule 1).

The decision is [ADR 0007](adr/0007-performance-against-the-control-group.md). The code is in
[`src/portorium/statistics/`](../src/portorium/statistics/): pure functions (`intervals.py`,
`ratio.py`, `means.py`, `power.py`, `weights.py`, `figures.py`, `observed.py`, `performance.py`,
`summary.py`, `quality.py`, `units.py`) that take values and return values, and the reads that
feed them (`queries.py`, `flags.py`, `inspected.py`), joined in `service.py` and served by
`api.py`.

## Contents

- [What is counted](#what-is-counted)
- [The figures](#the-figures)
- [Methods and formulas](#methods-and-formulas)
- [Weights and non-response](#weights-and-non-response)
- [The minimum](#the-minimum)
- [A worked example](#a-worked-example)
- [The control group's summary and the power helper](#the-control-groups-summary-and-the-power-helper)
- [How random checks are inspected](#how-random-checks-are-inspected)
- [What the figures do not prove](#what-the-figures-do-not-prove)
- [Settings](#settings)
- [API](#api)
- [How fast it is](#how-fast-it-is)
- [How it is checked](#how-it-is-checked)

## What is counted

Everything is computed as of a time, `as_of` (now by default), from the decision index and the
signed reports: only decisions taken and reports signed by then. Nothing is stored in advance; no
daily counts are kept.

**The control group's unit.** The draw is per declaration, so the control group counts each
declaration once ([architecture.md](architecture.md#the-unit-of-the-control-group)):

- a declaration is a **member** as of `as_of` if any of its versions decided by then was
  selected;
- it is counted once, at its **first selected version**, which gives its segment, its sampling
  rate and so its weight;
- its outcome is its **latest report** signed by `as_of`;
- it is **non-response**, never clean, when it was never inspected, when its latest report is
  `not_performed` or `inconclusive`, or when that report inspected a version earlier than its first
  selected one.

An amendment into a segment with a lower rate therefore leaves the declaration in the group, at
the weight of the version that was drawn. The weight is an approximation for a declaration amended
into a segment with a **higher** rate: one draw serves every version, so its probability of being
drawn is the highest rate among its versions, not its first selected version's. Its weight can then
be too high by the ratio of the two rates: 20 times for an amendment from a segment drawn at 1%
into one drawn at 20%. Taken together, the declarations amended from a rate `r₁` to a higher `r₂`
are over-counted by a factor `2 − r₁/r₂`, so up to twice. Such amendments are listed by
`GET /v1/performance/amendments`.

**A standing is not a flag.** An amended version is held at the control a lower version was given
([ADR 0015](adr/0015-a-control-once-ordered-stands.md)): its channel and control type in the index
are that control, and its fact records `standing_since_version`. Rules and thresholds flag only
the versions they hit or scored, so a version held only by its standing flags nothing, and a
selected version is a member at its own segment and rate whatever held it. What a figure counts
does not change for a declaration with one version.

**The random reference.** A random check is given the policy's random control type unless
something (a rule, a threshold, an officer) raised it. So random checks are a random sample only
at that control type: the members checked physically are those a rule sent to a physical check,
not a random sample of anything. Base rates, lifts and recalls are therefore computed only within
the random control type of the policies the members were drawn under, from the members checked at
it, and mean "among the declarations that nothing sent to a stricter control". At any other
control type, and before any random check is drawn, they are `"status": "no_random_reference"`;
the census precision there is still shown. A rule that recommends a control stricter than the
random control type sends its flagged random checks past it, so its recall there cannot be
measured (only one outranked by a rule of a stricter channel with a weaker control type could still
be checked at the random control type): it is `no_random_reference` too.

**What a rule could have flagged.** A rule version is measured only on the random checks it could
have flagged: those with a version, up to the one inspected, decided under a rule set that holds
it (for a threshold: under a policy that holds it). A version published mid-period is therefore
measured on its own period, its base rate spans the same period as its census, and its recall is
not diluted by random checks decided before it existed. The response adjustment of the weights is
counted over those random checks too, segment by segment, so a backlog in the version's own period
is corrected for, and a segment that never responded in that period is named in `unrepresented`.
The reported `control_group_response` is the one the weights use.

**What a rule flags.** A rule version flags a declaration when it hit **any** of its versions
decided by `as_of`. A **threshold** is `(signal, at_least, channel, control_type)` of a policy; it
flags a declaration when a version decided under a policy that holds it scored at least
`at_least`. The same four values in two policy versions are one threshold. For each declaration,
the first version flagged is kept, with its segment. A random check counts as flagged only when a
version up to the one inspected was flagged: a flag on a later version says nothing about what
the inspection found.

**The census.** A flagged declaration's latest report counts for the rule when it was performed and
inspected the version first flagged or a later one. A report on an earlier version says nothing
about the flag, like a report on a version before the one drawn.

**Segments.** A member belongs to the segment of its first selected version. In a rule's census, a
declaration belongs to the segment of the first version the rule flagged. A `segment` filter keeps
the members drawn there and the declarations flagged there.
A segment drawn at a rate of 0 has no member: the overall figures describe the segments that are
sampled, not those that are not.

**The result.** A report is an **irregularity** when one of its findings is of an infraction type,
and a **material irregularity** when such an infraction has a medium or high severity. This is not
the signed report's "material findings" ([reports.md](reports.md#the-result)), which lists every
finding of medium or high severity, infraction or not; the report is frozen and keeps its meaning,
and statistics name theirs `material_irregularity` everywhere. `compliant` and `irregularity` are
usable results. `not_performed` and `inconclusive` are non-response: an inconclusive report cannot
hold an infraction, so counting it as clean would lower every rate. Every count gives the
inconclusive share of its cell.

**The control type performed** is the one the report records (`control_performed`), not the one
instructed. Every figure is computed within it.

**Selectivity counts decided versions.** A rule version was evaluated on every decided version
whose rule set holds it, and a threshold on every version decided under a policy that holds it,
whether or not its signal arrived. Every other figure counts declarations.

## The figures

For each rule version or threshold, overall or in one segment, and within each control type
performed:

| Figure | What it is | Counted on |
|---|---|---|
| `selectivity` | Share of the decided versions it was evaluated on that it flagged | Decisions; no minimum |
| `precision` | Share of what it flagged that was irregular | The census (hybrid) or the flagged random checks (control group) |
| `base_rate` | Share of random checks that were irregular, weighted; at the random control type only | The random checks it could have flagged |
| `lift` | `precision / base_rate`; at the random control type only | Both |
| `recall` | Weighted share of irregular random checks that it flagged; at the random control type only | The random checks it could have flagged |
| `census_response`, `control_group_response` | Share of flagged declarations, and of the members it could have flagged, with a usable report | Always shown |

Each figure is given twice per control type: under `all`, counting every irregularity, and under
`material_irregularity`, counting only infractions of medium or high severity, so a rounding error
and a smuggling case do not count the same. A figure's `status` is `shown`,
`not_enough_inspections` (with what is `missing`) or `no_random_reference`.

**Two ways of measuring lift.** The method is chosen by the rule, never by the request:

- **`hybrid`**, the default. The precision is a census: every declaration the rule flagged and
  that was inspected. It is divided by the control group's base rate within the same control type
  performed. A rule that flags 1 declaration in 80 meets only a handful of random checks, but every
  declaration it flags is inspected, so this measures it within weeks.
- **`control_group`**, for a rule or threshold that recommends the default channel of a policy it
  flagged under. Its flagged declarations are not all inspected, so the census would be selected
  by other rules. Only random checks count: the flagged ones against all of them. Its precision
  comes from random checks too, so outside the random control type it is `no_random_reference`
  as well.

Recall is always measured on the control group: only random checks show what a rule misses.

## Methods and formulas

Every interval is two-sided, at the configured confidence level (`z` is its normal quantile, 1.96
at 95%).

**Wilson's score interval** for `x` events in `n` (`method: "wilson"`), with `p = x / n`:

    centre    = (p + z²/2n) / (1 + z²/n)
    halfwidth = z / (1 + z²/n) · sqrt(p(1 − p)/n + z²/4n²)

It is defined at no event (lower bound 0) and at every event (upper bound 1), where
`p ± z·sqrt(p(1 − p)/n)` collapses to a point.

**Weighted shares.** A weighted share is `Σ wᵢyᵢ / Σ wᵢ`. Its interval is Wilson's on **Kish's
effective sample size** `n_eff = (Σ wᵢ)² / Σ wᵢ²`, the number of unweighted observations the
weighted ones are worth; the figure's count gives `effective_n`.

**Miettinen and Nurminen's score interval** for a ratio `θ = p₁ / p₂` of independent proportions
(`method: "miettinen_nurminen"`). Under the hypothesis `p₁ = θ p₂`, the maximum-likelihood `p̃₂`
is the smaller root of `A p² + B p + C = 0` with `A = Nθ`, `B = −(n₁θ + x₁ + n₂ + x₂θ)`,
`C = x₁ + x₂` and `N = n₁ + n₂`, and `p̃₁ = θ p̃₂`. The score is

    T(θ) = (x₁/n₁ − θ x₂/n₂) / sqrt( N/(N − 1) · (p̃₁(1 − p̃₁)/n₁ + θ² p̃₂(1 − p̃₂)/n₂) )

and the interval is every `θ` with `|T(θ)| ≤ z`. `T` decreases in `θ`, so the bounds are where it
crosses `z` and `−z`; they are found by bisection on `log θ`, which needs only a bracket and cannot
diverge. With no event above, the lower bound is 0; with no event below, there is no upper bound.
When the base rate is weighted, `x₂` and `n₂` are its effective counts, `p̂₂ · n_eff` and `n_eff`.
Without the factor `N/(N − 1)` this is Koopman's interval.

**The control-group lift** (`method: "miettinen_nurminen_unflagged"`). The flagged random checks
are part of all random checks, so the two shares are not independent. The interval is computed for
the ratio `RR` of flagged to **unflagged** random checks, two independent groups, and mapped
through

    lift = RR / (s · RR + 1 − s)

where `s` is the weighted share of random checks flagged. `s` is estimated too, so it gets
Wilson's interval on Kish's effective sample size, and the lift, which increases with `RR` and moves
one way with `s` for a given `RR`, takes its lowest and highest values over the four corners of
the two intervals. An unbounded `RR` gives `1 / s`. With no unflagged random check, their rate is
unknown but at most 1, so `RR` runs from Wilson's lower bound for the flagged rate to unbounded.
Counting both uncertainties at full confidence makes the interval **conservative**: over seeded
replications it held the true lift 97 to 99.6% of the time at 95% when the rule has a lift, and
about 94.6% at a lift of exactly 1, where it is least conservative; treating `s` as known held it
only 56 to 95% of the time (see [How it is checked](#how-it-is-checked)).

**Newcombe's hybrid score interval** (`method: "newcombe"`, method 10 of Newcombe, 1998) for a
difference `p₁ − p₂` of independent proportions, from their Wilson intervals `[l₁, u₁]` and
`[l₂, u₂]`:

    lower = (p₁ − p₂) − sqrt((p₁ − l₁)² + (u₂ − p₂)²)
    upper = (p₁ − p₂) + sqrt((u₁ − p₁)² + (p₂ − l₂)²)

**Welch's interval** (`method: "welch"`) for a difference of means with unequal spreads:
`(m₁ − m₂) ± t · sqrt(s₁²/n₁ + s₂²/n₂)`, with the Welch–Satterthwaite degrees of freedom. A single
mean has the t interval `m ± t · s/√n` (`n − 1` degrees of freedom). Student's t quantile is found
by bisection on its distribution function, written with the regularised incomplete beta function
and evaluated by its continued fraction.

All of this is pure Python with no runtime dependency.

## Weights and non-response

A member drawn at rate `r` stands for `1 / r` declarations of its segment. A segment's members
that did not respond are missing; its respondents stand for them too. In a segment where `k` of
`m` members responded, each respondent weighs

    w = 1 / r  ×  m / k

so the base rate estimates the rate over every declaration, not over the segments sampled most.
This assumes that, within a segment, the members that did not respond are like those that did; the
response rate shown with every figure says how much rests on that. A segment whose members never
responded cannot be weighted: it is left out of every weighted figure and named in
`unrepresented`.

`PORTORIUM_STATISTICS_WEIGHTING=unweighted` gives every respondent a weight of 1. It is right for
an administration with one sampling rate whose segments respond alike, and biased otherwise.

## The minimum

A figure rests on one or two **cells**: the flagged declarations inspected (`flagged`), the random
checks (`control_group`), the flagged random checks (`flagged_control_group`), each within a
control type performed. Every cell must hold `PORTORIUM_STATISTICS_MIN_INSPECTIONS` usable
inspections (30 by default); a cell of random checks, which gives a base rate, must also hold
`PORTORIUM_STATISTICS_MIN_IRREGULARITIES` irregularities (10). A census or a group of flagged random
checks needs no irregularity: a rule whose 500 flagged declarations were all clean is shown, with
a lift whose interval starts at 0, rather than hidden for ever. Below that the figure is
`"status": "not_enough_inspections"`, with no value, and `missing` says what each short cell lacks:

```json
{"status": "not_enough_inspections", "method": "miettinen_nurminen", "value": null,
 "lower": null, "upper": null, "counts": [],
 "missing": [{"cell": "flagged", "irregularities": 0, "inspections": 29},
             {"cell": "control_group", "irregularities": 10, "inspections": 30}]}
```

The minimum counts events in the random checks, not inspections alone: at a base rate of 3%, 30
inspections often hold no irregularity at all. For material figures, the irregularities counted are
the material irregularities.
The minimum is a deployment setting with bounds and no request can lower it, so nobody can shop
for a cut-off that makes a rule look good. Selectivity counts decisions, not inspections, and has
no minimum; neither do response rates.

## A worked example

A rule sends chapter 64 to a documentary check. As of the end of the quarter:

- it flagged 400 declarations, 31 of them random checks; 380 have a usable report, all
  documentary, and 120 of them found an irregularity. Census response: 380 / 400 = 95%.
  Precision: 120 / 380 = 0.316, Wilson 95% interval 0.271 to 0.364;
- the control group has two segments, all checked at the documentary control:
  - A, drawn at 5%: 300 members, 270 responded, 27 irregular. Weight `1/0.05 × 300/270 = 22.22`;
  - B, drawn at 20%: 200 members, 190 responded, 38 irregular. Weight `1/0.2 × 200/190 = 5.263`.

The base rate is

    (27 × 22.22 + 38 × 5.263) / (270 × 22.22 + 190 × 5.263) = (600 + 200) / (6000 + 1000) = 0.114

against 65 / 460 = 0.141 unweighted: segment B, sampled four times as often, is also twice as
irregular, and pooling would over-count it. Kish's effective sample size is
`7000² / (270 × 22.22² + 190 × 5.263²) = 353.5`, so the base rate's interval is Wilson's for
`0.114 × 353.5 = 40.4` events in 353.5: 0.085 to 0.152.

The hybrid lift is `0.316 / 0.114 = 2.76`. Miettinen and Nurminen's interval for 120 in 380
against 40.4 in 353.5 is **2.00 to 3.83**: flagged declarations are irregular two to four times as
often as a random one, under a documentary check. If 9 of A's and 22 of B's irregular members were
flagged, the recall is `(9 × 22.22 + 22 × 5.263) / (27 × 22.22 + 38 × 5.263) = 0.395`, interval
0.265 to 0.541 on an effective 44.5: the rule catches about four irregular declarations in ten.

`test_the_worked_example_of_the_documentation` in `tests/unit/test_statistics_weighting.py`
computes this example and pins every number above.

## The control group's summary and the power helper

`GET /v1/performance/control-group` gives, for each segment with a member, the sampling rates its
members were drawn at, its members, its response rate and its base rate within each control type
performed (every irregularity and material irregularities; `no_random_reference` outside the random
control type), and the same overall, weighted. Each segment, and the whole group, carries an
**alert**: what its random references lack for the minimum. An empty alert means the minimum is
met.

`GET /v1/performance/control-group/power` answers how many random inspections with a usable result
measure an expected base rate `p` to a half-width `h`, or the inverse: the half-width a number of
inspections gives. The half-width is that of Wilson's interval at `p`, the interval shown, so it
is a little wider than the textbook `z·sqrt(p(1 − p)/n)` at low rates: a base rate of 3% to within
one point at 95% needs 1,143 inspections, against 1,118 by the textbook formula. Divide by the
response rate for the number of random selections, and by the sampling rate for the number of
declarations. Weighting makes the effective sample smaller than the count: multiply by
`n / effective_n` from the summary.

## How random checks are inspected

If officers inspect random checks more lightly than other inspections, fewer problems are found in
them, the base rate falls and every rule looks better than it is
([ADR 0013](adr/0013-officer-view-not-labelled.md)). `GET /v1/performance/random-quality` compares
the two, from each declaration's **first report** (revision 1, the inspection as it was performed)
signed in one calendar month (UTC), within each control type performed. Its kind follows **every
version up to the one inspected**, whose reasons the officer was shown: not only the decision the
inspection follows, which a standing may hold at a lower version's control
([ADR 0015](adr/0015-a-control-once-ordered-stands.md)). A report is **targeted** when one of
these versions' baseline, the outcome before the random raise, was a control (a control type other
than its policy's default and `none`), drawn or not: the officer was given reasons. It is a
**random check** when one of them was selected and none's baseline was a control, whatever its
channel, so that nothing but the draw sent it to a control (a rule on the default outcome, or one
routing to another channel with no control, may have hit it). Random checks here are therefore the
**unflagged part** of the set the base rates rest on: a drawn declaration whose baseline was
already a control is in the base rates, but counts here as targeted. A declaration opened with no
control outcome is in neither group. For a declaration with one version, this is that version's
draw and baseline, as before 0.2; a declaration drawn at version 1 and amended into a segment that
is not drawn stays a random check, and one amended out of a rule stays targeted. The kind is not
stored: every report the monitor reads is classified this way, including reports signed before
0.2 on declarations with several versions, whose kind can differ from the one the decision they
followed gave before.

| Comparison | Measure | Method |
|---|---|---|
| `waiting_seconds` | Mean time from the decision of the declaration's first version with a control outcome to the opening of the inspection; left out when no such version came before the opening | Welch |
| `active_seconds` | Mean active time, from the server's own events | Welch |
| `complete` | Share of reports with no checklist item unticked and no finding field left for the risk office (no blocker can be overridden, so these are what a report can leave open) | Newcombe |
| `checklist_coverage` | Mean share of the checklist ticked, over reports whose control type has a checklist | Welch |
| `outcome_captured` | Share of reports whose result is neither `not_performed` nor `inconclusive` | Newcombe |
| `direct_openings` | Share of inspections opened directly rather than with "start next" | Newcombe |

Each comparison gives both groups' values with their intervals and the difference, random minus
targeted, with its interval; a group with fewer inspections than the minimum shows what it lacks
instead.

**Never per officer, and never by subtraction.** Every figure is about one **cell**: the network or
an office, a control type, a kind (random or targeted), and the reports that carry the measure
(every report has an active time; only some have a waiting time or a checklist). A cell is shown
only if at least **five distinct officers** signed the reports it counts in the month; counting
officers per office would not do, since the one officer of an office of six who performs physical
checks, or the only one whose reports carry a checklist, would be the figure. Withholding is not
enough either, since the network row minus the cells shown would give the withheld ones away; so,
within each control type, kind and measure, while the withheld cells together have fewer than five
officers, the smallest shown cell (fewest officers, then fewest reports) is withheld too. A comparison with a kind withheld is withheld whole: its `status` is
`too_few_officers`, `withheld` names the kinds, and the counts of a withheld kind are `null`. The
same rule applies to offices as a whole (an office with fewer than five officers is folded into
the network row and listed in `folded_offices`) and to the network (`null` below five officers).
And each answer covers **one calendar month that has ended** (`month=2026-11`): months do not
overlap and do not change once over, so no two answers differ by a few inspections. A month in
progress, or a month that does not exist, is refused with `422`.

## What the figures do not prove

- **A lift is an association, not a cause.** Flagged declarations being irregular more often says
  the rule points at the right ones; it says nothing of what would happen without it.
- **Detection is not truth.** An irregularity is what an inspection found. A lighter inspection
  finds less, which is why the figures stay within the control type performed and why the
  random-check monitor exists. A gap there means the base rate, and so every lift, is biased.
- **A lift is measured among the declarations nothing sent to a stricter control.** The base rate
  comes from the random checks performed at the policy's random control type, which excludes those
  a rule or a threshold raised. A rule whose flagged declarations are checked more strictly than
  the random control type has no random reference at all; its precision is all there is.
- **Non-response is assumed to be at random within a segment.** If declarations that are never
  inspected, whose goods are gone, or whose analysis comes back inconclusive are more often
  irregular, the base rate is too low. The response rate and each cell's inconclusive share say
  how much rests on this.
- **The census and the control group share the flagged random checks.** This makes the hybrid
  interval wider than it needs to be, never narrower. The control-group lift's interval is
  conservative by construction.
- **Weighted intervals rest on Kish's effective sample size,** an approximation that ignores the
  correlation between a weight and the outcome. The weight of a declaration amended into a segment
  with a higher rate is too high, up to the ratio of the rates (see
  [What is counted](#what-is-counted)).
- **A 95% interval misses one time in twenty.** Across many rules, control types, segments and
  material and every-irregularity figures, some intervals will miss by chance; a single surprising
  figure is a reason to look, not a conclusion.
- **Looking again and again inflates false alarms.** Reading a rule's figures every week and acting
  the first time an interval excludes 1 (or includes it) is many tests, not one: the chance that
  one look misses is far more than one in twenty. Decide in advance when a rule will be judged (a
  date, or a number of inspections), and judge it then.
- **Figures for a past `as_of` are stable** once the decisions in flight at that moment are written
  (up to the longest plugin timeout), but a report revised later changes the outcome for every
  `as_of` after its signing.
- **Office figures are not officer figures.** The monitor shows no group of fewer than five
  officers, directly or by subtraction, and answers per month that has ended. It cannot stop an
  analyst who knows who worked where and when from narrowing things down with what they know.

## Settings

| Setting | Default | Bounds | What it does |
|---|---|---|---|
| `PORTORIUM_STATISTICS_WEIGHTING` | `inverse_rate` | `inverse_rate` or `unweighted` | How random checks are weighted ([above](#weights-and-non-response)) |
| `PORTORIUM_STATISTICS_CONFIDENCE` | `0.95` | 0.80 to 0.99 | The confidence level of every interval |
| `PORTORIUM_STATISTICS_MIN_IRREGULARITIES` | `10` | 5 to 1,000 | Irregularities each cell needs |
| `PORTORIUM_STATISTICS_MIN_INSPECTIONS` | `30` | 20 to 100,000, and at least the irregularities | Inspections each cell needs |

They are read at startup. No request can change them, and every response states them.

## API

Every route needs `rules:read` and is refused (`403 forbidden`) to any caller holding
`decisions:instruct`: officers, whatever other roles they hold, and the tokens they delegate. A
token delegated by an analyst reads them. Statistics are not limited by a token's office claim.
Every route but the monitor takes `as_of` (a time with its zone; now by default); the monitor takes
a `month` that has ended, and its `as_of` is that month's end. Every response states its `as_of`,
its `confidence` and the `settings` it used.

| Route | Gives |
|---|---|
| `GET /v1/performance/rules?rule_id=&segment=&as_of=&limit=&offset=` | Every rule version evaluated by `as_of` (or those of `rule_id`), with its figures; paginated |
| `GET /v1/rules/{id}/versions/{v}/performance?segment=&as_of=` | One rule version's figures (`404` if it does not exist) |
| `GET /v1/performance/thresholds?signal=&segment=&as_of=&limit=&offset=` | Every threshold of a policy that decided something by `as_of`, with its figures; paginated |
| `GET /v1/performance/control-group?segment=&as_of=` | The control group per segment and overall, with alerts |
| `GET /v1/performance/control-group/power?base_rate=&half_width=` or `&inspections=` | The inspections a base rate needs, or the half-width they give (exactly one of the two; `422` otherwise) |
| `GET /v1/performance/random-quality?month=YYYY-MM` | Random checks against targeted inspections within each control type, for the network and the offices that can be shown (`422` for a month not yet over) |
| `GET /v1/performance/amendments?as_of=&limit=&offset=` | The declarations amended after a control channel (P3's `amended_after_control`); paginated. Since ADR 0015 a later version is held at the earlier control, so its `channel` is that control or stricter; its `selected` still says whether the draw selected it |

A rule version or threshold gives `method` (`hybrid` or `control_group`), the `channel` and
`control_type` it recommends, `flagged` (declarations), `selectivity`, `census_response`
(`null` for the control-group method), `control_group_response`, `unrepresented` segments, and
`by_control_type`: for each control type performed, `all` and `material_irregularity`, each with
`precision`, `base_rate`, `lift` and `recall`. Each figure has `status`, `method`, `value`,
`lower`, `upper`, `counts` (each with `name`, `events`, `n`, `effective_n`, its `response` and the
`inconclusive` share of its cell) and `missing`. A report whose findings, control or active time
cannot be read stops the figures with `409 report_unreadable` and its `report_id`, as the
intelligence list does; so does a report built by a report builder whose frozen inputs statistics
do not read (builders 1 and 2 are read; the paths are in `reports/paths.py`), with its
`report_builder_version`.

A response from the end-to-end scenario (`tests/api/test_performance_scenario.py`), abridged to
the documentary lift; numbers rounded:

```json
{"data": {
  "as_of": "2030-01-01T00:00:00Z", "confidence": 0.95, "segment": null,
  "settings": {"weighting": "inverse_rate", "confidence": 0.95,
               "min_irregularities": 10, "min_inspections": 30},
  "rule": {
    "rule_id": "R-FD9A705C3F", "version": 1, "title": "Footwear, chapter 64",
    "method": "hybrid", "channel": "orange", "control_type": "documentary", "flagged": 80,
    "selectivity": {"status": "shown", "method": "wilson", "value": 0.333, "lower": 0.277,
                    "upper": 0.395, "missing": [],
                    "counts": [{"name": "evaluated", "events": 80, "n": 240, "effective_n": null,
                                "response": null, "inconclusive": null}]},
    "census_response": {"events": 77, "n": 80, "value": 0.963, "lower": 0.895, "upper": 0.987,
                        "method": "wilson"},
    "control_group_response": {"events": 68, "n": 79, "value": 0.861, "lower": 0.768,
                               "upper": 0.920, "method": "wilson"},
    "unrepresented": [],
    "by_control_type": [{"control_type": "documentary", "all": {
      "lift": {"status": "shown", "method": "miettinen_nurminen",
               "value": 1.879, "lower": 1.268, "upper": 2.893, "missing": [],
               "counts": [
                 {"name": "flagged", "events": 46, "n": 77, "effective_n": null,
                  "response": {"events": 77, "n": 80, "value": 0.963, "...": "..."},
                  "inconclusive": {"events": 0, "n": 77, "value": 0.0, "...": "..."}},
                 {"name": "control_group", "events": 24, "n": 68, "effective_n": 60.13,
                  "response": {"events": 68, "n": 79, "value": 0.861, "...": "..."},
                  "inconclusive": {"events": 0, "n": 68, "value": 0.0, "...": "..."}}]},
      "precision": "...", "base_rate": "...", "recall": "..."},
      "material_irregularity": "..."}]}},
 "error": null, "meta": null}
```

## How fast it is

`tests/perf/benchmark_statistics.py` fills an empty PostgreSQL database with synthetic decisions
(five offices, imports and exports, 2% amended once, 100 rules with 15% of decisions hit by one of
them, a signal scored on every decision, the control group drawn at 2% to 10%, and a signed report,
padded to a realistic size, for 90% of the declarations sent to control) and times each route
three times. It runs on demand, never in the test suite:

    PORTORIUM_TEST_DATABASE_URL=postgresql://... uv run python -m tests.perf.benchmark_statistics 100000 500000

Medians on PostgreSQL 14 on a developer laptop (Apple silicon), with no index beyond those of
migrations 0004 to 0006:

| Route | 100,000 declarations (102,000 decisions, 23,828 reports, 3,864 members) | 500,000 (510,000 decisions, 118,842 reports, 19,545 members) |
|---|---|---|
| Rule versions, a page of 10 | 0.35 s | 1.91 s |
| Rule versions, a page of 50 | 0.60 s | 3.72 s |
| Rule versions, a page of 100 | 1.01 s | 6.55 s |
| One rule version | 0.25 s | 1.48 s |
| Thresholds | 0.34 s | 1.90 s |
| Control group | 0.24 s | 1.44 s |
| Random-check quality, one month | under 0.01 s (no report that month) | 0.41 s |
| Amendments (P3's query) | 0.45 s | 2.52 s |

These were measured before the last optimisation (each random check's observation built once per
request instead of once per rule, and the flagged rows indexed by rule): on 19,545 random checks it
cut the pure computation for a page of 100 rule versions from 2.2 s to 1.0 s, so the pages of rule
versions are now about a second faster at 500,000 declarations.

Time grows linearly with the store. A page costs the reads (the members and their decided
versions 0.4 s, the latest reports 0.9 s, the page's hits 0.25 s at 500,000) plus about 10 ms of
pure computation per rule version and 20,000 random checks. These are analysts' pages, not the
decision path, so no daily counts and no new index are kept. Restricting the latest reports to the
declarations a figure needs is the first thing to do if a store grows well beyond this.

## How it is checked

- **Intervals against independent implementations.** Wilson's interval matches statsmodels'
  `proportion_confint(method="wilson")` to 1e-12 and Newcombe's published 95% intervals; Newcombe's
  difference matches statsmodels' `method="newcomb"` and his published examples; Welch's interval
  matches statsmodels' `tconfint_diff(usevar="unequal")` to 1e-9; the t quantile matches SciPy's
  `t.ppf` to 1e-9 relative, from 1 to 10,000 degrees of freedom. statsmodels and SciPy are
  development dependencies only.
- **The ratio interval** matches statsmodels' `confint_proportions_2indep(compare="ratio",
  method="score")` (Miettinen and Nurminen, solved there as Nam's cubic) to 1e-7 relative on 21
  cases at 80%, 95% and 99%, including no event and every event above. Where statsmodels 0.15
  breaks, when the second group has every event (it answers 0.7857 to 0.7857 for 10/40 against
  100/100, and complex numbers for 30/30 against 30/30), the bounds are checked to be roots of the
  score equation instead. A worked example in the test's docstring follows the arithmetic by hand.
- **Coverage, by seeded replication** (`tests/unit/test_statistics_coverage.py`), each test
  requiring the stated minimum at 95%:
  - the control-group lift, 2,000 replications in each of eight configurations from 3% to 80%
    flagged: 97.3% to 99.6% (at least 95% required, which treating `s` as known fails: 94.6% on
    the 3% configuration);
  - a rule with no lift (n = 300, half flagged, both rates 10%): 94.6% (at least 94% required,
    where the interval is least conservative);
  - the hybrid lift, whose census shares the flagged random checks, 1,000 replications in each of
    three configurations: 97.0% to 99.0%;
  - both lifts **weighted**, through `flag_performance` itself (two segments drawn at 10% and 40%),
    2,000 replications: hybrid 97.4%, control group 99.2% (at least 94% required). The coverage of
    a conservative interval barely moves if Kish's effective counts are replaced by raw counts, so
    a separate test computes one weighted draw independently and requires both intervals to equal
    those on Kish's effective counts.
- **The review's cases** (`tests/unit/test_statistics_reference.py`), on populations of up to
  300,000 declarations generated with fixed seeds: a physical rule has no random reference outside
  the documentary random check; a version published for the last tenth of the period has a recall
  and a lift whose intervals hold the truth; a random check flagged only after its inspection is
  not flagged; a census that found nothing is shown; inconclusive reports are counted apart. From
  the second review: a late version whose period had a backlog in one segment gets a base rate
  that holds the truth (12%) at 30% response there, and names the segment when it never responded;
  a random check with no decided version is eligible for nothing; a physical rule's recall at the
  documentary random check is withheld. `tests/unit/test_statistics_quality.py` holds the
  monitor's cases: an office where one officer performs every physical check, a folded office's
  lone physical officer, the cells folded within a control type, and, from the final review, a
  measure (the checklist, the waiting time) that only one officer's reports carry, and the cells
  folded within a measure.
- **An end-to-end scenario** decides 240 declarations through the API with a known irregularity
  probability for each, inspects and signs what was sent to control through the real routes (with
  random checks, flagged or not, never inspected or not performed), and requires the precision,
  base rate, lift, recall and selectivity intervals to hold the true values, on SQLite and
  PostgreSQL. It checks the plumbing; the coverage tests check the statistics.
- **Small cases** pin non-response, amendments, the minimum, the method of a default-channel rule,
  a rule stricter than the random control type, a version published mid-period, thresholds,
  `as_of`, the monitor's office threshold, complementary folding and months, that officers are
  refused, and that no parameter changes the method, the confidence or the minimum.
