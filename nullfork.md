# NullFork — Gameplay Instructions

**NullFork** is a two-player asymmetric arcade game set on a circular 16-sector × 4-tier polar matrix. Instead of treating a "fork" as a dead-end `if/else` branch, gameplay models **Copy-on-Write (COW) branching**, **sector rotation**, **conflict resolution**, and **merge barriers** inside a 2-minute match window.

---

## Roles & Win Condition

* **Player 1 — Architect (Forker):** Aims and drops tetromino-arc pieces, forks the Mainline into a speculative COW snapshot, rotates the branch radially, and decides whether to **Merge** or **Discard**.
* **Player 2 — Aegis (Resolver):** Orbits the outer shield, cycles the **Detached HEAD** tie-break polarity, and fires **Chord Pulses** across `[-1, 0, +1]` sectors to resolve polarity conflicts and trim Mainline pressure.
* **Objective:** Maximize **Merge Score** and **Resonance (`RES ×1`–`×5`)** before the `02:00` timer expires while keeping **Coherence** above `0%`.

---

## Polarities & Matrix Mechanics

Each cell carries one of three polarities:

* **CYN** (Cyan)
* **GLD** (Gold)
* **AMB** (Amber)

### Mainline vs. Forked Branch

* **Mainline Ring:** The primary 16×4 polar ring. Completing all 16 sectors in any tier triggers a **Ring Clear**, awarding points, boosting Resonance, and restoring Coherence.
* **Speculative COW Fork:** Pressing **Fork `[F]`** clones the Mainline into an outer dashed ring. While a fork is active, incoming pieces lock into the fork rather than directly mutating the Mainline.
* **Conflicts (`CONF`):** Whenever a Forked cell and a Mainline cell occupy the same `(sector, tier)` with different polarities, a pulsing rose **conflict marker** appears. Unmerged conflicts slowly erode Coherence in **Drift** and **Overload** modes.

### Merge & Rollback

* **Clean Merge (`Enter`):** Fast-forwards non-conflicting fork cells into the Mainline, builds Resonance, and awards a bonus.
* **Conflict Merge (`Enter`):** Resolves colliding cells using P2's **Detached HEAD** polarity as the tie-breaker, at a Coherence cost.
* **Discard (`Backspace`):** Drops the speculative fork and restores the Mainline without committing changes.

---

## Controls

### Player 1 — Architect (Keyboard)

| Action | Key | Notes |
| :--- | :--- | :--- |
| Aim Sector | `←` / `→` | Wraps modulo 16 |
| Fast Drop | `↓` | Accelerates piece lock interval |
| Fork COW Snapshot | `F` | Clones Mainline into outer branch |
| Rotate Branch | `Q` / `E` | Shifts the active fork (`DIV` counter) |
| Merge Branch | `Enter` | Commits fork into Mainline |
| Discard Fork | `Backspace` | Rolls back unmerged branch |

### Player 2 — Aegis (Keyboard)

| Action | Key | Notes |
| :--- | :--- | :--- |
| Orbit Shield | `A` / `D` | Rotates the outer Aegis arc |
| Cycle Detached HEAD | `C` | Changes tie-break polarity (`CYN` / `GLD` / `AMB`) |
| Chord Pulse | `Space` | Resolves conflicts & trims top tile on `[-1, 0, +1]` sectors |

### Global & Gamepad Controls

* **Global Keys:** `P` / `Esc` (Pause), `R` (Reset match), top-bar buttons for **Mode** (`Drift` / `Zen` / `Overload`), **Audio**, **Fork**, **Merge**, and **Discard**.
* **Gamepad:** Left Stick orbits/aims, `X` forks, `Y` cycles Detached HEAD, `RB` merges, `LB` discards, `A` / `RT` fires Chord Pulse, `Start` pauses, `Select` resets.

---

## Modes

* **Drift:** Standard pacing with conflict erosion and overflow penalties.
* **Zen:** Relaxed drop cadence with minimal/no Coherence collapse for experimenting with forks and merges.
* **Overload:** Faster piece locks and heavier conflict pressure for high-multiplier runs.