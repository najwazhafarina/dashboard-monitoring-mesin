import sqlite3

c = sqlite3.connect("file:backend.db?mode=ro", uri=True)
print("mesin     hari(WIB)    baris  counter_min  counter_maks  baris_STOPPED")
for r in c.execute("""
    SELECT m.machine_code, date(s.recorded_at, '+7 hours') AS hari, COUNT(*), MIN(s.value_num), MAX(s.value_num),
           (SELECT COUNT(*) FROM machine_signals e WHERE e.machine_id = s.machine_id AND e.signal_name = 'execution' AND e.value_text = 'STOPPED'
              AND date(e.recorded_at, '+7 hours') = date(s.recorded_at, '+7 hours'))
    FROM machine_signals s JOIN machines m USING (machine_id)
    WHERE s.signal_name = 'characteristics_all'
    GROUP BY m.machine_code, hari ORDER BY hari, m.machine_code"""):
    print(f"{r[0]:<9} {r[1]}  {r[2]:>6}  {r[3]!s:>11}  {r[4]!s:>12}  {r[5]:>12}")