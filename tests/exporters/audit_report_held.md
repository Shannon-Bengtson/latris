## Diagram

### Causal Loop Diagram

```mermaid
flowchart LR
    n0["Shift length"]
    n1["Burnout"]
    n2["Volunteers"]
    n3["Recognition"]
    n4["Travel time"]
    n0 -->|"+"| n1
    n1 -->|"-"| n2
    n2 -->|"-"| n0
    n0 -->|"+"| n4
    n4 -->|"+"| n1
    n3 -->|"+"| n2
    n2 -->|"+"| n3
    linkStyle 0,3,4,5,6 stroke:#2e8b57,stroke-width:2px
    linkStyle 1,2 stroke:#c0392b,stroke-width:2px
```

Feedback loops:

- **R1** (reinforcing): Shift length → Burnout → Volunteers → Shift length (+1 alternative route)
- **R2** (reinforcing): Volunteers → Recognition → Volunteers

## Results

The latest run of each analysis on this model, by the kind of analysis. Every value a run changed or sampled is listed with where it came from.

### Structural analysis

#### Causal Loop Diagram: influence and dependence

_Run <when>._

Influence and dependence of 5 factors: 0 influential, 1 relay, 0 dependent, 4 autonomous; the ranking was stable at power 3, so the indirect figures count chains of 3 links; 2 factor(s) change class once indirect links count.

| Class | Factors | Reads as |
|---|---|---|
| influential | none | acts on much, acted on by little: a driver, set from outside the rest of the map |
| relay | Volunteers | acts on much and is acted on by much: a change here is passed on and comes back |
| dependent | none | acted on by much, acts on little: where the map's effects arrive |
| autonomous | Burnout, Recognition, Shift length, Travel time | little of either: weakly tied to the rest of the map |

| Factor | Acts on | Acted on by | Direct class | Influence | Dependence | Class |
|---|---|---|---|---|---|---|
| Volunteers | 2 | 2 | relay | 26.7% | 26.7% | relay |
| Burnout | 1 | 2 | dependent | 20.0% | 20.0% | autonomous (changed) |
| Recognition | 1 | 1 | autonomous | 20.0% | 20.0% | autonomous |
| Shift length | 2 | 1 | influential | 20.0% | 20.0% | autonomous (changed) |
| Travel time | 1 | 1 | autonomous | 13.3% | 13.3% | autonomous |

Acts on and acted on by count a factor's own links. Influence and dependence are its share of what leaves it and what reaches it, counting chains of 3 links. A factor is high on either when it is above the mean of the factors. Every link counts the same: its sign, weight or strength is not read.

#### Causal Loop Diagram: network measures

_Run <when>._

Network measures of 5 factors and 7 links: 1 connected part(s), 2 communities (modularity 0.11); most paths run through Volunteers, Burnout, Shift length.

| Factor | In | Out | Betweenness | Closeness | Eigenvector | Reaches | Reached by | Part | Community |
|---|---|---|---|---|---|---|---|---|---|
| Volunteers | 2 | 2 | 0.750 | 0.667 | 0.884 | 4 | 4 | 1 | 2 |
| Burnout | 2 | 1 | 0.417 | 0.500 | 1.000 | 4 | 4 | 1 | 1 |
| Shift length | 1 | 2 | 0.417 | 0.571 | 1.000 | 4 | 4 | 1 | 1 |
| Recognition | 1 | 1 | 0.000 | 0.444 | 0.335 | 4 | 4 | 1 | 2 |
| Travel time | 1 | 1 | 0.000 | 0.444 | 0.757 | 4 | 4 | 1 | 1 |

How each measure is computed here:

- **Degree.** In-degree: the factors that act on it. Out-degree: the factors it acts on. Direction followed; a link counts once whatever its sign.
- **Betweenness.** The share of shortest directed paths between other pairs of factors that pass through it (Brandes' algorithm), divided by (N − 1)(N − 2). A pair with no directed path adds nothing. Sign and weight not read.
- **Closeness.** Outward, along directed links: with r factors reachable and S the summed steps to them, (r / (N − 1)) × (r / S) (Wasserman & Faust), so reaching little of the map scores low; 0 when it reaches nothing.
- **Eigenvector.** Direction, sign and weight ignored: a factor scores high when its neighbours do. Worked out inside each connected part and scaled so the part's highest is 1: compare within a part, not across parts. 0 for a factor with no link.
- **Reach.** Reach: the factors a chain of directed links leads to from it. Reached by: the factors with a chain to it. Outcomes reached: how many of the model's outcomes are in its reach.
- **Community.** Groups with more links inside than expected by chance: greedy modularity (Clauset, Newman & Moore), direction, sign and weight ignored. A community never spans unconnected parts; a factor with no link is its own.

## Decisions

- **Keep Shift length -> Burnout as it is** (about _Shift length → Burnout_) — _The committee doubted it._  _proposed by AI, for Test Runner, <when>_

## What the person reviewed

_An AI built this model, stopping at each phase to check with the person who asked for it. This is what they said — their words as relayed, not a sign-off — and where the AI carried on without them._

- **Framing — the decision, the reader, the expected answer:** “We are deciding whether to shorten shifts.”  _Test Runner, <when>_
- **Structure — what's in the map, and what can be changed:** not asked — the person asked the AI to just build.
- **Values — the estimates the answer depends on most:** not reached.
- **Surprise — the result against what was expected:** not reached.
- **Testing — what failed, and the tests nobody had confirmed:** not reached.
- **Audience — who the report is written for:** not asked — The committee knows the context.

