# agentpytest-harness-fhir

FHIR healthcare harness for [agentpytest](https://github.com/piyushbhavsarr/agentpytest).

## No-egress mode (read this first)

Per the agentpytest spec §9 risks, the healthcare domain leads with
**no-egress defaults**. `evaluate_on_fhir(..., no_egress=True)` is the
default and refuses to call any non-`localhost` FHIR endpoint. Pair it
with a local-first judge (e.g. an Ollama / vLLM model behind a localhost
URL) so PHI never leaves your network during evaluation. Pass
`no_egress=False` only if you have explicit data-handling clearance.

## What it covers

The harness scores autonomous clinical / scheduling agents against past
**completed encounters** in your EHR. Ground truth is the recorded
encounter outcome (scheduled disposition, discharge note, follow-up
booked). The agent is shown the patient context as its prompt, then its
proposed plan is scored for semantic equivalence against the recorded
outcome.

Scoring uses the configured `Judge` rather than byte equality so a
proposal worded as "schedule a 30-min telehealth follow-up in two weeks"
scores well against a recorded "telemedicine f/u, 14d."

## Usage

```python
from agentpytest.judge import Judge
from agentpytest_harness_fhir import evaluate_on_fhir

def my_agent(invocation):
    return "schedule telehealth follow-up in 2 weeks; refill metformin"

report = evaluate_on_fhir(
    encounter_ids=["enc-001"],
    agent_fn=my_agent,
    judge=Judge("ollama/llama3"),  # local model
    fhir_base_url="http://localhost:8080/fhir",  # required when no_egress=True
)
```

For tests / CI without any FHIR server, pass `encounters=` directly with a
list of `EncounterRecord` objects loaded from a JSON fixture.

Install live extras with `pip install agentpytest-harness-fhir[live]` to
pull in `fhirclient`. The base install is fixture-only.
