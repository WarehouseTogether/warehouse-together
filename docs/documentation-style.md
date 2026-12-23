# Writing warehouse process guides

Write for the person doing the work. Use the source page catalogue, handset process and installed defaults to verify names and behaviour; identify where deployed configuration may differ. Keep implementation plans separate from operator instructions.

## Process guide structure

1. Explain the purpose, responsible role, and entry condition.
2. List prerequisites and platform preparation using exact page/action names.
3. Give numbered operator steps in the order performed, including configuration-dependent prompts.
4. Explain what completion changes: stock location/quantity, document status, and task state.
5. Name the next role and link to the next process.
6. Cover likely exceptions with an owner, recovery action, and verification.
7. Put configuration details after the operator flow, or link to an administrator guide.

Use sentence-case headings, one H1 per file, **bold** for visible UI labels, and `code` for identifiers/settings/status values. Use tables for choices, settings, or comparable outcomes. Define terms at first use and use the same term throughout: platform means browser application; handset means the scanner/mobile workflow; LPN means a container's licence-plate identifier.

Describe actual boundaries clearly: allocated is not moved; scanned is not necessarily saved; packed or loaded is not shipped. Describe incomplete functionality explicitly and label manual site procedures as such. Never invent a button, approval queue, integration, retry guarantee, or automatic status transition to make a journey look complete.

Use relative links and connect every new guide from its section index. Keep walkthrough quantities reconcilable, identify example values as examples, and distinguish expected acceptance outcomes from tests actually executed. Check links, headings, and relevant source behaviour when updating documentation. Update conflicting summaries and roadmap entries in the same change without rewriting historical reviews as current certification.
