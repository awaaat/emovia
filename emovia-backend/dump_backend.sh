#!/bin/bash

# Output file
OUTPUT_FILE="backend.txt"

# Clear old output
> "$OUTPUT_FILE"

echo "Dumping Python backend code into $OUTPUT_FILE ..."
echo "Generated on: $(date)" >> "$OUTPUT_FILE"
echo "==========================================" >> "$OUTPUT_FILE"

# Find and dump only useful Python source files
find . \
  -type f \
  -name "*.py" \
  ! -path "./venv/*" \
  ! -path "*/migrations/*" \
  ! -path "*/__pycache__/*" \
  ! -name "__init__.py" \
  | sort | while read -r file
do
    echo -e "\n\n==========================================" >> "$OUTPUT_FILE"
    echo "FILE: $file" >> "$OUTPUT_FILE"
    echo "==========================================" >> "$OUTPUT_FILE"

    cat "$file" >> "$OUTPUT_FILE"
done

echo "Done. All backend Python code saved to $OUTPUT_FILE"