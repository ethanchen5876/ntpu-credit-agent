"""Pure-Python control for historical evaluations only. No service imports this module."""
from credit_agent.agent import Agent, preference_update
from credit_agent.tools import normalized


class RuleBaseline(Agent):
    def _parse(self, run, session, question, section_ids, form):
        text = normalized(question)
        preferences, changed = preference_update(text, session.preferences)
        return preferences, changed, self._route(session, text, changed, section_ids)

    def _review(self, run, question):
        pass
