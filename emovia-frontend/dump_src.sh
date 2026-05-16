#!/bin/bash

OUTPUT="src_dump.txt"

echo "===== PROJECT STRUCTURE =====" > "$OUTPUT"
tree src >> "$OUTPUT"

echo -e "\n\n===== SOURCE FILES =====\n" >> "$OUTPUT"

find src \( -name "*.js" -o -name "*.jsx" -o -name "*.ts" -o -name "*.tsx" \) -type f | while read file
do
  echo -e "\n===== $file =====\n" >> "$OUTPUT"
  cat "$file" >> "$OUTPUT"
  echo -e "\n" >> "$OUTPUT"
done

echo "Done. Output saved to $OUTPUT"