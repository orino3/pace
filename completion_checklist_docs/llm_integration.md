## LLM Integration (CRITICAL)

**This is a core test of developer capability with modern AI tools**

**Requirements:**

- Must use a modern, capable LLM
- Implement structured output parsing (JSON mode or structured prompts)
- Handle rate limits gracefully
- Implement fallback logic if LLM fails
- Track token usage and costs per request
- Store prompts in config files (easy to iterate/improve)

**Use Cases for LLM:**

1. Industry classification from website content (REQUIRED)
2. State extraction from addresses (REQUIRED)
3. Entity matching validation (REQUIRED)
4. Parsing messy lawsuit descriptions (if needed)
5. Extracting structured data from unstructured text

**Prompt Engineering:**

- Use clear, specific prompts with examples
- Request JSON output format for easy parsing
- Include confidence scores in outputs
- Handle cases where LLM returns "uncertain"