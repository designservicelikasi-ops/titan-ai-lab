from .intelligence import AgentsPage, ArenaPage, CommandPage, MissionPage, OverviewPage
from .knowledge import BrainPage, DocumentPage, EvolutionPage, LearningPage, MemoryPage, ResearchPage, SkillPage
from .operations import ActivityPage, BusinessPage, CloudPage, ExecutionPage, FinancePage, QAPage, SettingsPage

GROUPS = [
    ("Pilotage", [OverviewPage, CommandPage, AgentsPage, ArenaPage, MissionPage]),
    ("Savoir", [LearningPage, SkillPage, MemoryPage, BrainPage, EvolutionPage]),
    ("Travail", [BusinessPage, ExecutionPage, ResearchPage, DocumentPage, FinancePage]),
    ("Système", [CloudPage, ActivityPage, QAPage, SettingsPage]),
]
