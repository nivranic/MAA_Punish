from maa.agent.agent_server import AgentServer
from action.basics.ScreenShot import ScreenShot
from action.basics.PPOverride import PPOverride
from action.basics.ChainLoopCircuit import ChainLoopCircuit
from action.basics.RoleSelection import PresetTeamRoster, RoleSelection
from action.basics.Post_Stop import PostStop
from action.basics.Notice import Notice
from action.basics.RedmeeCode import RedeemCode
from action.basics.RedmeeCode import CheckRedeemCode
from action.basics.InterfaceZone.LoadRoiZone import LoadRoiZone
from action.basics.ResetCount import ResetCount
from action.basics.AuditPurchase import AuditPurchase
from action.basics.AuditPurchaseReconcile import AuditPurchaseReconcile
from action.basics.ClickAnchor import ClickAnchor
from action.activity.PixelSnack import PixelSnack
from action.activity.StorySkip import StorySkip
from action.activity.JoystickHold import JoystickHold
from action.basics.ScopedRecovery import ScopedRecovery
from action.basics.combat_start_failure import CombatStartFailure
from action.basics.r03_unconfirmed_settlement import R03UnconfirmedSettlement
from action.basics.daily_progress import (
    DailyProgressAdmit,
    DailyProgressCheck,
    DailyProgressMark,
    DailyProgressReset,
)

from action.combat.entry.runner import CombatRunner
from action.combat.entry.roguelike3_resume import R03CombatRunner
from action.combat.reactive_dodge import DodgeAfterWarning

from recognition.exclusives.CheckResolution import CheckResolution
from recognition.exclusives.AutoCounter import AutoCounter
from recognition.exclusives.NextStageRecognition import NextStageRecognition
from recognition.exclusives.CacheRole import CacheRole
from recognition.exclusives.ExpressionRecognition import ExpressionRecognition
from recognition.exclusives.CheckBlueZone import CheckBlueZone
from recognition.exclusives.CheckROIZoneCache import CheckROIZoneCache
from recognition.exclusives.D08MapSettlement import D08MapSettlement
from recognition.exclusives.PurchaseObservation import (
    D12PurchaseObservation, D13PurchaseObservation, D14PurchaseObservation,
)

from sink.resolution_check import AspectRatioChecker
from sink.ui_offset_warning import (
    UiOffsetWarningContextSink,
    UiOffsetWarningTaskerSink,
)
from sink.uid_module_reset import UidModuleReset


# 上游 main 合并进来的组件导入（2026-12-18）
from action.basics.ActionUntilHit import ActionUntilHit
from action.basics.CheckUID import CheckUID
from action.basics.ClearBoxCache import ClearBoxCache
from action.basics.ConsumeCage import ConsumeCage
from action.basics.MainStoryChapterSelect import MainStoryChapterSelect
from action.basics.NextCandidate import NextCandidate
from action.basics.PlanTeamAction import PlanTeam
from action.basics.Override import Override
from action.basics.ReadTeamRoster import ReadTeamRoster
from action.basics.ScanRoles import ScanRoles
from action.basics.SelectRole import SelectRole
from action.basics.SiegePickRole import SiegePickRole
from recognition.exclusives.BoxCacheFresh import BoxCacheFresh
from recognition.exclusives.ClashPrompt import ClashPrompt
from recognition.exclusives.TeamRosterNeeded import TeamRosterNeeded
from recognition.exclusives.MainStoryLatestLevel import MainStoryLatestLevel
from recognition.exclusives.MainStoryUnfinishedChapter import (
    MainStoryUnfinishedChapter,
)

@AgentServer.custom_recognition("D12PurchaseObservation")
class Agent_D12PurchaseObservation(D12PurchaseObservation):
    pass


@AgentServer.custom_recognition("D13PurchaseObservation")
class Agent_D13PurchaseObservation(D13PurchaseObservation):
    pass


@AgentServer.custom_recognition("D14PurchaseObservation")
class Agent_D14PurchaseObservation(D14PurchaseObservation):
    pass

@AgentServer.custom_action("AuditPurchase")
class Agent_AuditPurchase(AuditPurchase):
    pass


@AgentServer.custom_action("DailyProgressAdmit")
class Agent_DailyProgressAdmit(DailyProgressAdmit):
    pass


@AgentServer.custom_recognition("DailyProgressCheck")
class Agent_DailyProgressCheck(DailyProgressCheck):
    pass


@AgentServer.custom_recognition("D08MapSettlement")
class Agent_D08MapSettlement(D08MapSettlement):
    pass


@AgentServer.custom_action("DailyProgressMark")
class Agent_DailyProgressMark(DailyProgressMark):
    pass


@AgentServer.custom_action("DailyProgressReset")
class Agent_DailyProgressReset(DailyProgressReset):
    pass


@AgentServer.custom_action("AuditPurchaseReconcile")
class Agent_AuditPurchaseReconcile(AuditPurchaseReconcile):
    pass

@AgentServer.custom_action("ScopedRecovery")
class Agent_ScopedRecovery(ScopedRecovery):
    pass


@AgentServer.custom_action("CombatStartFailure")
class Agent_CombatStartFailure(CombatStartFailure):
    pass


@AgentServer.custom_action("R03UnconfirmedSettlement")
class Agent_R03UnconfirmedSettlement(R03UnconfirmedSettlement):
    pass


@AgentServer.tasker_sink()
class Tasker_AspectRatioChecker(AspectRatioChecker):
    pass


@AgentServer.tasker_sink()
class Tasker_UidModuleReset(UidModuleReset):
    pass


@AgentServer.tasker_sink()
class Tasker_UiOffsetWarning(UiOffsetWarningTaskerSink):
    pass


@AgentServer.context_sink()
class Context_UiOffsetWarning(UiOffsetWarningContextSink):
    pass

@AgentServer.custom_action("LoadROIZone")
class Agent_LoadROIZone(LoadRoiZone):
    pass


@AgentServer.custom_recognition("CheckROIZoneCache")
class Agent_CheckROIZoneCache(CheckROIZoneCache):
    pass


@AgentServer.custom_recognition("CheckBlueZone")
class Agent_CheckBlueZone(CheckBlueZone):
    pass


@AgentServer.custom_recognition("CacheRole")
class Agent_CacheRole(CacheRole):
    pass


@AgentServer.custom_recognition("CheckRedeemCode")
class Agent_CheckRedeemCode(CheckRedeemCode):
    pass


@AgentServer.custom_action("RedeemCode")
class Agent_RedeemCode(RedeemCode):
    pass


@AgentServer.custom_action("Notice")
class Agent_Notice(Notice):
    pass


@AgentServer.custom_action("PostStop")
class Agent_PostStop(PostStop):
    pass


@AgentServer.custom_recognition("NextStageRecognition")
class Agent_NextStageRecognition(NextStageRecognition):
    pass


@AgentServer.custom_action("RoleSelection")
class Agent_RoleSelection(RoleSelection):
    pass


@AgentServer.custom_action("R03CombatRunner")
class Agent_R03CombatRunner(R03CombatRunner):
    pass


@AgentServer.custom_action("DodgeAfterWarning")
class Agent_DodgeAfterWarning(DodgeAfterWarning):
    pass


@AgentServer.custom_recognition("AutoCounter")
class Agent_AutoCounter(AutoCounter):
    pass


@AgentServer.custom_recognition("CheckResolution")
class Agent_CheckResolution(CheckResolution):
    pass


@AgentServer.custom_action("ChainLoopCircuit")
class Agent_ChainLoopCircuit(ChainLoopCircuit):
    pass


@AgentServer.custom_action("PPOverride")
class Agent_PPOverride(PPOverride):
    pass


@AgentServer.custom_action("ScreenShot")
class Agent_ScreenShot(ScreenShot):
    pass


@AgentServer.custom_recognition("ExpressionRecognition")
class Agent_ExpressionRecognition(ExpressionRecognition):
    pass


@AgentServer.custom_action("ResetCount")
class Agent_ResetCount(ResetCount):
    pass


@AgentServer.custom_action("CombatRunner")
class Agent_CombatRunner(CombatRunner):
    pass


@AgentServer.custom_action("ClickAnchor")
class Agent_ClickAnchor(ClickAnchor):
    pass


@AgentServer.custom_action("PresetTeamRoster")
class Agent_PresetTeamRoster(PresetTeamRoster):
    pass


@AgentServer.custom_action("PixelSnack")
class Agent_PixelSnack(PixelSnack):
    pass


@AgentServer.custom_action("StorySkip")
class Agent_StorySkip(StorySkip):
    pass


@AgentServer.custom_action("JoystickHold")
class Agent_JoystickHold(JoystickHold):
    pass


# 上游 main 合并进来的组件注册（2026-12-18）
@AgentServer.custom_recognition("ClashPrompt")
class Agent_ClashPrompt(ClashPrompt):
    pass
@AgentServer.custom_recognition("TeamRosterNeeded")
class Agent_TeamRosterNeeded(TeamRosterNeeded):
    pass
@AgentServer.custom_recognition("BoxCacheFresh")
class Agent_BoxCacheFresh(BoxCacheFresh):
    pass
@AgentServer.custom_action("CheckUID")
class Agent_CheckUID(CheckUID):
    pass
@AgentServer.custom_action("SiegePickRole")
class Agent_SiegePickRole(SiegePickRole):
    pass
@AgentServer.custom_recognition("MainStoryLatestLevel")
class Agent_MainStoryLatestLevel(MainStoryLatestLevel):
    pass
@AgentServer.custom_recognition("MainStoryUnfinishedChapter")
class Agent_MainStoryUnfinishedChapter(MainStoryUnfinishedChapter):
    pass
@AgentServer.custom_action("MainStoryChapterSelect")
class Agent_MainStoryChapterSelect(MainStoryChapterSelect):
    pass
@AgentServer.custom_action("SelectRole")
class Agent_SelectRole(SelectRole):
    pass
@AgentServer.custom_action("ReadTeamRoster")
class Agent_ReadTeamRoster(ReadTeamRoster):
    pass
@AgentServer.custom_action("ScanRoles")
class Agent_ScanRoles(ScanRoles):
    pass
@AgentServer.custom_action("PlanTeam")
class Agent_PlanTeam(PlanTeam):
    pass
@AgentServer.custom_action("ClearBoxCache")
class Agent_ClearBoxCache(ClearBoxCache):
    pass
@AgentServer.custom_action("NextCandidate")
class Agent_NextCandidate(NextCandidate):
    pass
@AgentServer.custom_action("ConsumeCage")
class Agent_ConsumeCage(ConsumeCage):
    pass
@AgentServer.custom_action("Override")
class Agent_Override(Override):
    pass


@AgentServer.custom_action("ActionUntilHit")
class Agent_ActionUntilHit(ActionUntilHit):
    pass
