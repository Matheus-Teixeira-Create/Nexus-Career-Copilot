import re

with open('cline://cache/1797906410295_n7uz9/32e12886-9426-46c4-8f5d-44ae0b9430a2.result.txt', 'r') as f:
    content = f.read()

# Find all issue numbers and their node_ids
# The pattern is: "number": NNN ... "node_id": "PVTI_..."
pattern = r'"number": (\d+).*?"node_id": "(PVTI_[^"]+)'
matches = re.findall(pattern, content, re.DOTALL)
for num, nid in matches:
    print(f'Issue #{num}: {nid}')