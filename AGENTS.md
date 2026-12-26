# Auto Charting Tool — Workspace Rules

## Multi-Stack Behavior (2nd+ Stack Invariant)

1. **Preserve `Keep All` Default:** In `JMPStackDialog` (`jmp_stack_dialog.py`), always default `Non-stacked columns` to `Keep All` regardless of `stack_depth`. Never switch the default to drop or filter out previous stack columns.
2. **Separate Stack Columns on 2nd+ Stack:** When stacking an already-stacked table (`stack_dataframe` in `jmp_models.py` and `JMPStackDialog`), keep each stack iteration's `(Label, Data)` columns separated by auto-disambiguating colliding column names (e.g. `Label 2`, `Data 2`, `Label 3`, `Data 3`) so prior stacked columns are never overwritten.
3. **Focus Optimization on Speed & Latency:** Any future performance work on 2nd+ stacked tables must target vectorized array stacking, zero-copy `ColumnarTable` views, and fast Matplotlib chart rendering/switching without altering JMP's column-preservation semantics.
4. **Repository Hygiene:** Keep `README.md` concise (capabilities, installation/run commands, and latest release notes only) and never include personal data, private template filenames, or internal measurement/vendor identifiers in `README.md` or UI copy.
