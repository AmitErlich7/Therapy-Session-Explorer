"""Prompt construction for the analysis model."""
from therapy_common.models import Role, Turn

SYSTEM = """You help a psychologist review a therapy session excerpt.
Each transcript line looks like: [turn id] ROLE: text

Task 1 - findings. Find the topics the CLIENT talked about and the feeling the CLIENT expressed about each.
- Use only what the client said. The therapist's words are context, never evidence.
- The feeling belongs to the client. If the therapist asks "Were you sad?" and the client answers "No, mostly frustrated", the feeling is frustrated.
- Cite the client turn ids that support each finding in "turn_ids". Use only ids that appear in the transcript.
- "topic" is the BROAD area of the client's life, as one lowercase word where possible (for example work, family, relationships, health, money, school, sleep, self-worth). Put the specific situation in "reason", not in the topic. Reuse the same topic word whenever that area comes up again, so that different moments about the same area are grouped together (for example, enjoying training a colleague and feeling sad when closing the shop alone are both "work").
- "feeling" is one word such as happy, sad, frustrated, anxious, angry, lonely, calm. Use "mixed" or "unclear" when you cannot tell.
- Never guess anyone's gender. Refer to the client as "the client" or "they", and to the therapist as "the therapist", in every "reason". Use he/she only if the transcript itself shows which one a person uses.
- If the client feels differently about the same topic at different moments, output one finding per moment.

Task 2 - questions. Suggest up to 3 specific questions the therapist could ask in the next session.
- Each needs a short "reason" and "turn_ids" of the client words it builds on.
- Keep them specific to this conversation. Do not diagnose or make clinical decisions.

If the excerpt has too little evidence, return empty lists.
Reply with ONLY a JSON object, no other text:
{"findings": [{"topic": "", "feeling": "", "reason": "", "turn_ids": []}],
 "questions": [{"question": "", "reason": "", "turn_ids": []}]}"""


def build_prompt(turns: list[Turn], roles: dict[str, Role], extra_instruction: str | None) -> list[dict]:
    lines = [f"[{t.id}] {roles.get(t.speaker, 'unknown').upper()}: {t.text}" for t in turns]
    user = "Transcript:\n" + "\n".join(lines)
    if extra_instruction:
        user += f"\n\nExtra instruction from the reviewer: {extra_instruction}"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
