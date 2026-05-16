#!/bin/bash

OUTPUT="models_dump.txt"
> "$OUTPUT"

dump_file() {
  local filepath="$1"
  if [ -f "$filepath" ]; then
    echo "================================================================" >> "$OUTPUT"
    echo "FILE: $filepath" >> "$OUTPUT"
    echo "================================================================" >> "$OUTPUT"
    cat "$filepath" >> "$OUTPUT"
    echo -e "\n" >> "$OUTPUT"
  fi
}

# users/models
dump_file "users/models/base.py"
dump_file "users/models/client.py"
dump_file "users/models/peer.py"
dump_file "users/models/__init__.py"

# triage/models (split across multiple files)
dump_file "triage/models/__init__.py"
dump_file "triage/models/assessment.py"
dump_file "triage/models/flags.py"
dump_file "triage/models/intake.py"
dump_file "triage/models/intervention.py"
dump_file "triage/models/moderation.py"
dump_file "triage/models/pathway.py"
dump_file "triage/models/routing.py"
dump_file "triage/models/safety.py"
dump_file "triage/models/safety_check.py"
dump_file "triage/models/wellbeing.py"

# all other apps with models/models.py
for app in ai analytics gamification journal licensing matching notifications resources rooms; do
  dump_file "$app/models/models.py"
  dump_file "$app/models/__init__.py"
done

# apps with flat models.py (not in a subdirectory)
dump_file "moderation/models.py"
dump_file "organizations/models.py"
dump_file "payments/models.py"

echo "Done! Output written to $OUTPUT"
echo "Total lines: $(wc -l < $OUTPUT)"