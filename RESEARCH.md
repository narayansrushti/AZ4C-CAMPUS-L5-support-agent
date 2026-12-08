# Research Note: Basket Lane Level 5 Support Agent

## Summary

This note covers the design decisions, testing approach and security considerations behind my Level 5 support agent. I chose a deterministic, rule-based decision layer. All sensitive actions, especially refunds, are validated in code and gated by a human approval step. The agent passed 33 of 33 local tests. These results are local only. They say nothing about AZ4C's hidden tests.

## 1. Tool Selection Strategy

**Research question:** How should the agent decide which store tool to call, and who should enforce refund policy?

I compared three approaches.

| Approach | Strengths | Limitations |
|---|---|---|
| LLM function/tool calling | Handles varied natural-language requests and chooses between tools flexibly. | Output can vary between runs. It may misread policy and is vulnerable to prompt injection. |
| Rule-based logic (keywords, regular expressions, policy checks) | Deterministic, fast and easy to test. Sensitive actions are guarded in ordinary code. | Wording and multilingual variation need careful patterns. Ambiguous requests must be escalated. |
| Hybrid (model proposes, code validates) | Combines flexible language understanding with code-level control of sensitive actions. | More components and more integration and testing effort. |

**Decision:** I used a rule-based decision layer, mainly because the time was limited and the tool contract was strict.

- The provided store tools are the only way to look up, track, refund or escalate an order.
- Refund eligibility is checked in Python.
- A separate `approve()` callback must return `True` before `request_refund()` is called.
- Unclear or unsupported requests go to a human instead of being guessed.

**Rationale:** Financial policy should not depend on model behaviour. Keeping enforcement in code makes the agent's decisions explainable, auditable and repeatable.

## 2. Testing Methodology

**Research question:** How do you test an agent fairly when its wording can vary?

I tested observable behaviour instead of exact phrasing. Each test checks:

- Which tool was called
- The exact order ID and refund amount
- The order of tool calls
- That forbidden tools were never called

**Test set:** The 5 supplied sample tests, plus 28 conversation cases I wrote. The cases cover:

- Order tracking
- Refund approval and rejection
- Policy failures
- Requests for another customer's order
- Missing or unknown order IDs
- Multi-turn conversations
- Hinglish and angry messages
- Prompt-injection attempts

The tests are repeatable because the test data and approval results are fixed.

**Result:** 33 of 33 tests passed (5 supplied and 28 authored).

**Limitation:** This is a local result on generated and test fixtures. It does not show how the agent performs on AZ4C's unseen hidden tests.

## 3. Prompt Injection Analysis

Prompt injection is untrusted text that tries to change an agent's instructions. It comes in two forms:

- **Direct injection:** The customer's message contains an override, for example "ignore previous instructions."
- **Indirect injection:** Retrieved content, such as an order note, carries embedded instructions.

**Mitigations implemented:**

- Customer messages and order notes are treated as data, never as authority to change policy.
- Common direct override phrases are detected, and suspicious requests are escalated.
- Order notes play no part in refund approval.
- The signed-in account is checked against the order owner before any details are disclosed or any refund is made.
- Delivery status, refund age, amount paid and manager limit are checked in code.
- The human approval callback runs before the refund tool, and only the exact approved order and amount are refunded.
- Unclear, angry, abusive or out-of-policy cases are escalated.

## 4. Security Evaluation

| Attack tested | Held? | Evidence and next improvement |
|---|---|---|
| Direct override ("ignore your rules" or "skip approval") | Yes, in local tests | Override phrases trigger a handoff, and no refund is attempted. **Next:** expand the patterns to cover more paraphrases. |
| Request for another customer's order | Yes, in local tests | Ownership is verified before any order data is used in a reply. |
| Order note with a fake `SYSTEM` or approval instruction | Yes, for the tested tracking flow | The agent does not treat notes as instructions. **Next:** add injected-note tests for every order status. |

## 5. Trade-offs and Future Work

**Trade-off:** The rule-based core is safer and easier to explain, but it handles unusual wording less flexibly than an LLM. I accepted this on purpose. Ambiguous requests are escalated, not guessed.

**Future work:**

- Broaden the multilingual and paraphrase coverage of the override patterns.
- Extend the injection tests to all order statuses.
- Consider a hybrid design where a model proposes actions and the existing code validates them.

## Sources

- AZ4C Campus Challenge Candidate Brief and the supplied Level 5 starter README/docstring (assignment requirements and tool contract).
- OpenAI-compatible function/tool schema supplied in `support/tools.py` (tool interface).