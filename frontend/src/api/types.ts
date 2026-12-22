/** Friendly aliases for the generated OpenAPI types (`npm run api:types`). */
import type { components } from "./schema";

type Schemas = components["schemas"];

export type Me = Schemas["MeResponse"];
export type LoginResult = Schemas["LoginResponse"];
export type SessionInfo = Schemas["SessionInfo"];
export type SessionList = Schemas["SessionList"];
export type CaptchaChallenge = Schemas["CaptchaChallenge"];
export type TotpSetup = Schemas["TotpSetupResponse"];
export type RecoveryCodes = Schemas["RecoveryCodesResponse"];
export type Role = Me["role"];
export type PublicStatsResponse = Schemas["PublicStats"];
export type ClientErrorReportBody = Schemas["ClientErrorReport"];
export type Skill = Schemas["SkillOut"];
export type DeveloperSkill = Schemas["DeveloperSkillOut"];
export type DeveloperProfile = Schemas["DeveloperProfileOut"];
export type DeveloperProfileUpdate = Schemas["DeveloperProfileUpdate"];
export type ClientProfile = Schemas["ClientProfileOut"];
export type ClientProfileUpdate = Schemas["ClientProfileUpdate"];
export type StoredFileInfo = Schemas["FileOut"];
export type PortfolioItem = Schemas["PortfolioItemOut"];
export type PortfolioItemCreate = Schemas["PortfolioItemCreate"];
export type PortfolioItemUpdate = Schemas["PortfolioItemUpdate"];
export type Certificate = Schemas["CertificateOut"];
export type ExternalReview = Schemas["ExternalReviewOut"];
export type ExternalReviewUpdate = Schemas["ExternalReviewUpdate"];
export type PublicProfile = Schemas["DeveloperPublicProfile"];
export type SkillTest = Schemas["SkillTestOut"];
export type Attempt = Schemas["AttemptOut"];
export type AttemptQuestion = Schemas["AttemptQuestion"];
export type AnswerAccepted = Schemas["AnswerAccepted"];
export type AttemptResult = Schemas["AttemptResult"];

// Projects and the CPM planner (spec §7.3, §9.10, §10.2)
export type Project = Schemas["ProjectOut"];
export type ProjectDraft = Schemas["DraftOut"];
export type ProjectCreate = Schemas["ProjectCreate"];
export type ProjectUpdate = Schemas["ProjectUpdate"];
export type ProjectListItem = Schemas["ProjectListItem"];
export type ProjectListPage = Schemas["Page_ProjectListItem_"];
export type ProjectStatus = ProjectListItem["status"];
export type Slot = Schemas["SlotOut"];
export type SlotIn = Schemas["SlotIn"];
export type Milestone = Schemas["MilestoneOut"];
export type MilestoneIn = Schemas["MilestoneIn"];
export type Dependency = Schemas["DependencyIn"];
export type PreviewMilestone = Schemas["PreviewMilestone"];
export type CpmNode = Schemas["CpmNodeOut"];
export type CpmPreview = Schemas["CpmPreviewOut"];
export type Plan = Schemas["PlanOut"];
export type PlanPreviewIn = Schemas["PlanPreviewIn"];
export type PublishIn = Schemas["PublishIn"];
export type CancelIn = Schemas["CancelIn"];

// Marketplace, sealed bids and eligibility (spec §9.2, §10 Marketplace/Bids)
export type ProjectCard = Schemas["ProjectCard"];
export type ProjectDetail = Schemas["ProjectDetail"];
export type SlotCard = Schemas["SlotCard"];
export type RecommendedProject = Schemas["RecommendedProject"];
export type ProjectCardPage = Schemas["Page_ProjectCard_"];
export type BidCreate = Schemas["BidCreate"];
export type BidUpdate = Schemas["BidUpdate"];
export type Bid = Schemas["BidOut"];
export type BidPage = Schemas["Page_BidOut_"];
export type BidDetail = Schemas["BidDetailOut"];
export type BidReason = Schemas["BidReason"];
export type EligibilityIn = Schemas["EligibilityIn"];
export type EligibilityOut = Schemas["EligibilityOut"];
export type ClientBids = Schemas["ClientBidsOut"];
export type ClientBid = Schemas["ClientBidOut"];
export type ConstraintCheck = Schemas["ConstraintCheck"];
export type TermsChange = Schemas["TermsChange"];
export type TermsPreview = Schemas["TermsPreviewOut"];
// Role assessment (role assessment spec §9).
export type AssessmentStatus = Schemas["AssessmentStatusOut"];
export type AssessmentStatusName = AssessmentStatus["status"];
export type AssessmentBlueprint = Schemas["BlueprintOut"];
export type AssessmentResult = Schemas["AssessmentResultOut"];
export type AssessmentAttempt = Schemas["AttemptStateOut"];
export type AssessmentStarted = Schemas["StartedOut"];
export type AssessmentQuestion = Schemas["QuestionOut"];
export type AssessmentAnswer = Schemas["AnswerOut"];
export type FocusEventResult = Schemas["FocusEventOut"];
export type FocusEventType = Schemas["FocusEventIn"]["type"];
export type HeartbeatResult = Schemas["HeartbeatOut"];
export type RoleAssessmentHistoryItem = Schemas["HistoryItemOut"];
export type AssessmentLine = Schemas["AssessmentLineOut"];
export type PublicRoleAssessment = Schemas["PublicRoleAssessment"];
export type AdminCodingItem = Schemas["SessionItem"];
export type AdminCodingSession = Schemas["SessionDetail"];
export type AdminCodingSnapshot = Schemas["SnapshotOut"];
export type FlaggedAssessment = Schemas["FlaggedItemOut"];
export type AssessmentDetail = Schemas["AttemptDetailOut"];
export type AdminQuestion = Schemas["QuestionAdminOut"];
// Phase 6: reputation (spec §10.2 Reputation, §13.5 #16).
export type DeveloperReputation = Schemas["DeveloperReputation"];
export type ReputationParameters = Schemas["ReputationParameters"];
export type ReputationHistoryItem = Schemas["ReputationHistoryItem"];
export type ReputationChange = Schemas["ReputationChange"];
export type ReputationHistoryPage = Schemas["Page_ReputationHistoryItem_"];

// Team formation (spec §9.2–§9.8, §10.2 Formation; Phase 7)
export type FormationRunCreate = Schemas["FormationRunCreate"];
export type FormationRunAccepted = Schemas["FormationRunAccepted"];
export type FormationRun = Schemas["FormationRunOut"];
export type FormationRunSummary = Schemas["FormationRunSummary"];
export type RunResult = Schemas["RunResult"];
export type TeamMember = Schemas["TeamMemberOut"];
export type TeamOption = Schemas["TeamOption"];
export type ConfirmTeam = Schemas["ConfirmOut"];
export type BidExplanationOut = Schemas["BidExplanationOut"];
export type JobOut = Schemas["JobOut"];
export type Preset = FormationRunCreate["preset"];

// Team lifecycle and notifications (spec §10.2 Team, Notifications; Phase 8)
export type TeamForClient = Schemas["TeamForClient"];
export type TeamForMember = Schemas["TeamForMember"];
export type TeamView = TeamForClient | TeamForMember;
export type TeamMemberForClient = Schemas["TeamMemberForClient"];
export type TeamMemberForMember = Schemas["TeamMemberForMember"];
export type MyInvitations = Schemas["MyInvitationsOut"];
export type MyInvitation = Schemas["MyInvitationOut"];
export type MyMembership = Schemas["MyMembershipOut"];
export type ClientTeamCard = Schemas["ClientTeamCard"];
export type RepairOut = Schemas["RepairOut"];
export type RepairCandidate = Schemas["RepairCandidate"];
export type LeadChangeRequest = Schemas["LeadChangeRequestOut"];
export type NotificationItem = Schemas["NotificationOut"];
export type NotificationPage = Schemas["Page_NotificationOut_"];
export type NotificationPreferences = Schemas["Preferences"];
export type PreferenceItem = Schemas["PreferenceItem"];
export type ActionResult = Schemas["ActionOut"];

// Workspace: tasks (spec §7.5, §10.2 Tasks; D143, D144, D148, D168, D172)
export type TaskStatus = Schemas["TaskCard"]["status"];
export type TaskDifficulty = Schemas["TaskCard"]["difficulty"];
export type TaskCard = Schemas["TaskCard"];
export type TaskDetail = Schemas["TaskDetail"];
export type TaskPage = Schemas["Page_TaskCard_"];
export type TaskCreate = Schemas["TaskCreate"];
export type TaskPatch = Schemas["TaskPatch"];
export type TaskMove = Schemas["TaskMove"];
export type MoveOption = Schemas["MoveOption"];
export type TaskEvidence = Schemas["EvidenceOut"];
export type EvidenceCreate = Schemas["EvidenceCreate"];
export type PersonRef = Schemas["PersonRef"];

// Workspace: weekly check-ins (spec §10.2 Check-ins; D145)
export type Checkin = Schemas["CheckinOut"];
export type CheckinCreate = Schemas["CheckinCreate"];
export type CheckinFeed = Schemas["CheckinFeed"];

// Workspace: comments and discussion (spec §10.2; D146)
export type CommentItem = Schemas["CommentOut"];
export type CommentPage = Schemas["Page_CommentOut_"];
export type Thread = Schemas["ThreadOut"];
export type ThreadPage = Schemas["Page_ThreadOut_"];
export type ThreadCreate = Schemas["ThreadCreate"];

// Workspace: project files (spec §10.2 Files; D147)
export type ProjectFile = Schemas["ProjectFile"];
export type ProjectFilePage = Schemas["Page_ProjectFile_"];

// Workspace: monitoring (spec §10.2 Monitoring; D151, D152)
export type DashboardForClient = Schemas["DashboardForClient"];
export type DashboardForMember = Schemas["DashboardForMember"];
export type Dashboard = DashboardForClient | DashboardForMember;
export type RiskItem = Schemas["ProjectRisk"];
export type RiskList = Schemas["RiskList"];
export type ActivityItem = Schemas["ActivityItem"];
export type ActivityPage = Schemas["Page_ActivityItem_"];
export type EvidenceSummary = Schemas["EvidenceSummary"];
export type GithubEvidence = Schemas["GithubOut"];
export type GithubMember = Schemas["GithubMember"];
export type MyProject = Schemas["MyProject"];
export type MyProjectPage = Schemas["Page_MyProject_"];
export type MemberEvidence = Schemas["MemberEvidence"];
export type PlanForecast = Schemas["PlanForecast"];
export type ForecastNode = Schemas["ForecastNode"];

// Money (spec §10.2 Money, Milestones, Splits, Disputes; D181–D199, D215–D217)
export type Wallet = Schemas["Wallet"];
export type WalletLine = Schemas["WalletLine"];
export type WalletPage = Schemas["Page_WalletLine_"];
export type PaymentsForClient = Schemas["PaymentsForClient"];
export type PaymentsForMember = Schemas["PaymentsForMember"];
export type Payments = PaymentsForClient | PaymentsForMember;
export type MilestoneMoney = Schemas["MilestoneMoneyOut"];
export type PayoutForClient = Schemas["PayoutForClient"];
export type PayoutForMember = Schemas["PayoutForMember"];
export type PolicyDetails = Schemas["PolicyOut"];
export type StartQuote = Schemas["StartQuote"];
export type EscrowResult = Schemas["EscrowOut"];
export type Submission = Schemas["SubmissionOut"];
export type SubmitBody = Schemas["SubmitIn"];
export type ApproveBody = Schemas["ApproveIn"];
export type ChangesBody = Schemas["ChangesIn"];
export type ApprovalResult = Schemas["ApprovalOut"];
export type SplitView = Schemas["SplitOut"];
export type SplitShare = Schemas["SplitShareOut"];
export type Earnings = Schemas["Earnings"];
export type EarningLine = Schemas["EarningLine"];
export type AwaitingApproval = Schemas["AwaitingApproval"];
export type AwaitingItem = Schemas["AwaitingItem"];

// Phase 11: reviews, contests, the post-mortem and client reputation (D224–D247).
export type ReviewStatusView = Schemas["ReviewStatusOut"];
export type PendingReview = Schemas["PendingReview"];
export type ReviewView = Schemas["ReviewOut"];
export type ReviewListView = Schemas["ReviewList"];
export type ReviewKind = ReviewView["kind"];
export type ReviewBody =
  Schemas["ClientToDevReviewIn"] | Schemas["DevToDevReviewIn"] | Schemas["DevToClientReviewIn"];
export type ContestBody = Schemas["ContestIn"];
export type ContestView = Schemas["ContestOut"];
export type PostMortemForClient = Schemas["PostMortemForClient"];
export type PostMortemForMember = Schemas["PostMortemForMember"];
export type PostMortem = PostMortemForClient | PostMortemForMember;
export type ClientReputationView = Schemas["ClientReputationOut"];
export type ClientAnalyticsView = Schemas["ClientAnalytics"];

// Phase 12: disputes (D266–D269, D292, D293).
export type CaseIn = Schemas["CaseIn"];
export type DisputeOpened = Schemas["DisputeOut"];
export type DisputeView = Schemas["CaseView"];
export type DisputeList = Schemas["DisputeList"];
export type DisputeListItem = Schemas["DisputeListItem"];
export type DisputeStatement = Schemas["StatementOut"];
export type DisputeEvidence = Schemas["DisputeEvidenceOut"];
export type EvidenceTabInfo = Schemas["EvidenceTab"];
export type AdminDisputeItem = Schemas["AdminDisputeItem"];
export type AdminDisputeList = Schemas["AdminDisputeList"];
export type AdminDisputeDetail = Schemas["AdminCaseDetail"];
export type DisputeResolveIn = Schemas["ResolveIn"];
export type DisputePreview = Schemas["PreviewOut"];
export type DisputeStatus = DisputeView["status"];
export type DisputeCategory = DisputeView["category"];
export type DisputeOutcomeKind = DisputeResolveIn["outcome"];
export type EvidenceKind = DisputeEvidence["kind"];
export type StatementBody = Schemas["StatementIn"];
export type CaseProcess = Schemas["CaseProcess"];
export type AdminCaseProcess = Schemas["AdminCaseProcess"];
export type CaseOffer = Schemas["OfferOut"];
export type CaseQuestion = Schemas["InfoRequestOut"];
export type CaseDecision = Schemas["DecisionOut"];
export type CaseAppeal = Schemas["AppealOut"];
export type OutcomeFacts = Schemas["OutcomeFacts"];
export type OutcomeIn = Schemas["OutcomeIn"];
export type AppealIn = Schemas["AppealIn"];
export type EvidenceRef = Schemas["EvidenceRef"];
export type DecisionBody = Schemas["CaseDecisionIn"];
export type AppealDecisionBody = Schemas["AppealDecisionIn"];
export type DisputeOverview = Schemas["DisputeOverview"];
export type DecisionTemplates = Schemas["TemplateList"];
export type AppealQueue = Schemas["AppealQueue"];

// Integrity flags and review contests for admins (§13.5 screen 47; D229, D235, D269–D272)
export type FlagList = Schemas["FlagList"];
export type FlagItem = Schemas["FlagItem"];
export type FlagDetail = Schemas["FlagDetail"];
export type FlagRule = FlagItem["rule"];
export type FlagStatus = FlagItem["status"];
export type FlagDecision = Schemas["FlagDecisionOut"];
export type FlagEffectRow = Schemas["EffectRow"];
export type FlagReview = Schemas["VisibleReview"];
export type ContestList = Schemas["ContestList"];
export type ContestItem = Schemas["ContestItem"];
export type ContestDetail = Schemas["ContestDetail"];
export type ContestStatus = ContestItem["status"];

// Users for admins (§13.5 screen 44; D275, D294)
export type AdminUserList = Schemas["AdminUserList"];
export type AdminUserItem = Schemas["AdminUserItem"];
export type AdminUserDetail = Schemas["AdminUserDetail"];
export type AdminUserRole = AdminUserItem["role"];
export type AdminUserStatus = AdminUserItem["status"];
export type AccountAction = Schemas["AccountActionOut"];
export type CreateAdminResult = Schemas["CreateAdminOut"];
export type VerificationList = Schemas["VerificationList"];
export type VerificationItem = Schemas["VerificationItem"];

// Projects for admins (§13.5 screen 45; D276, D303)
export type AdminProjectList = Schemas["AdminProjectList"];
export type AdminProjectItem = Schemas["AdminProjectItem"];
export type AdminProjectDetail = Schemas["AdminProjectDetail"];
export type ProjectCancelResult = Schemas["CancelOut"];

// The admin dashboard (§13.5 screen 43; D280)
export type AdminDashboard = Schemas["Dashboard"];

// Platform alerts (§13.5 screen 48; D274)
export type AlertList = Schemas["AlertList"];
export type AlertItem = Schemas["AlertItem"];
export type AlertDetail = Schemas["AlertDetail"];
export type AlertSeverity = AlertItem["severity"];

// Platform settings for admins (§13.5 screen 54; D277)
export type SettingsView = Schemas["SettingsOut"];
export type SettingsHistory = Schemas["SettingsHistory"];
export type SettingsDiff = Schemas["SettingsDiff"];

// The audit log for admins (§13.5 screen 55; D278)
export type AuditPage = Schemas["AuditPage"];
export type AuditEntry = Schemas["AuditEntry"];
export type ChainCheck = Schemas["ChainCheck"];

// Reputation tools, payments and formation runs for admins (§13.5 screens 50, 51, 46; D279)
export type AdminReputation = Schemas["AdminReputation"];
export type AdminJobQueued = Schemas["JobQueued"];
export type PaymentsSummary = Schemas["PaymentsSummary"];
export type LedgerPage = Schemas["LedgerPage"];
export type LedgerTxn = Schemas["LedgerTxn"];
export type LedgerTxnDetail = Schemas["LedgerTxnDetail"];
export type AdminWallet = Schemas["AdminWallet"];
export type LedgerVerifyRun = Schemas["VerifyRun"];
export type AdminRun = Schemas["AdminRunOut"];
export type AdminRunPage = Schemas["Page_AdminRunOut_"];

// Fairness analytics and content for admins (§13.5 screens 52, 53; D280, D281)
export type FairnessAnalytics = Schemas["FairnessAnalytics"];
export type SimulationList = Schemas["SimulationList"];
export type Simulation = Schemas["SimulationOut"];
export type AdminSkill = Schemas["AdminSkill"];
export type ImportReport = Schemas["ImportReport"];
export type CodingChallenge = Schemas["ChallengeOut"];
export type ChallengeTest = Schemas["TestOut"];
export type ChallengeSolution = Schemas["SolutionOut"];
export type ChallengeVerification = Schemas["VerificationOut"];

// Coding challenges for developers (§13.5 screen 14; D312, D326)
export type CodingOverview = Schemas["CodingOverview"];
export type SkillCoding = Schemas["SkillCoding"];
export type PracticeItem = Schemas["PracticeItem"];
export type PracticeChallenge = Schemas["PracticeOut"];
export type CodingSample = Schemas["SampleOut"];
export type CodingAttempt = Schemas["CodingAttemptOut"];
export type CodingTestResult = Schemas["CodeTestResult"];
export type CodingQueued = Schemas["AttemptQueued"];
export type CodingSessionContent = Schemas["SessionContent"];
export type CodingSessionResult = Schemas["SessionResult"];
export type CodingSessionStarted = Schemas["SessionStarted"];
export type CodingSessionPulse = Schemas["SessionPulse"];

// Agreements, plan changes and the payment timeline (§25.5)
export type Agreement = Schemas["AgreementOut"];
export type AgreementTerms = Schemas["AgreementTerms"];
export type AgreementMilestone = Schemas["AgreementMilestone"];
export type AgreementItem = Schemas["AgreementItem"];
export type AgreementVersions = Schemas["AgreementVersions"];
export type AgreementEdit = Schemas["AgreementEditIn"];
export type PlanChange = Schemas["PlanChangeOut"];
export type PlanChanges = Schemas["PlanChanges"];
export type PlanChangeBody = Schemas["PlanChangeIn"];
export type PaymentEvent = Schemas["PaymentEvent"];
export type PaymentTimeline = Schemas["PaymentTimeline"];

// Client trust (§25.3)
export type ClientTrust = Schemas["ClientTrust"];
export type ClientRecord = Schemas["ClientRecordOut"];
export type ClientReview = Schemas["ClientReviewOut"];
export type ClientReviewPage = Schemas["Page_ClientReviewOut_"];
export type ReviewResponse = Schemas["ReviewResponseOut"];
export type ProjectPayments = Schemas["ProjectPayments"];
export type ProjectPaymentsPage = Schemas["Page_ProjectPayments_"];
export type PaymentRecord = Schemas["PaymentRecordOut"];
export type ClientTrustHistory = Schemas["ClientTrustHistory"];
export type SearchPreferences = Schemas["SearchPreferences-Output"];
export type SearchPreferencesInput = Schemas["SearchPreferences-Input"];
export type CardClient = Schemas["CardClient"];

// Sanctions, their appeals and restricted mode (§25.7)
export type SanctionKind = Schemas["SanctionKind"];
export type SanctionScope = Schemas["SanctionScope"];
export type SanctionStatus = Schemas["SanctionStatus"];
export type SanctionFactors = Schemas["FactorsIn"];
export type SanctionBody = Schemas["SanctionIn"];
export type SuspensionBody = Schemas["SuspensionIn"];
export type DirectSanctionBody = Schemas["DirectSanctionIn"];
export type DecisionSanctionBody = Schemas["DecisionSanctionIn"];
export type Sanction = Schemas["SanctionOut"];
export type SanctionAppeal = Schemas["SanctionAppealOut"];
export type SanctionAppealBody = Schemas["SanctionAppealIn"];
export type SanctionAppealDecisionBody = Schemas["SanctionAppealDecisionIn"];
export type SanctionAppealQueue = Schemas["SanctionAppealQueue"];
export type MySanctions = Schemas["MySanctions"];
export type AdminSanction = Schemas["AdminSanctionOut"];
export type AdminUserSanctions = Schemas["AdminUserSanctions"];
export type CaseSanction = Schemas["CaseSanction"];
export type SectionName = Schemas["SectionOut"];
export type ReportBody = Schemas["ReportIn"];
export type MyReport = Schemas["MyReport"];
export type MyReports = Schemas["MyReports"];
export type ReportCategory = Schemas["ReportIn"]["category"];
export type ReportTarget = Schemas["ReportIn"]["target_type"];
export type ReportActionBody = Schemas["ReportActionIn"];
export type ReportAction = Schemas["ReportActionIn"]["action"];
export type ContentRule = Schemas["HideIn"]["reason_category"];
export type AdminReport = Schemas["AdminReport"];
export type AdminReportItem = Schemas["AdminReportItem"];
export type AdminReportList = Schemas["AdminReportList"];
export type CaseManifest = Schemas["Manifest"];
export type ManifestItem = Schemas["ManifestItem"];
export type ManifestKind = Schemas["ManifestItem"]["kind"];
export type VerifyResult = Schemas["VerifyOut"];
export type CaseExport = Schemas["CaseExportOut"];
export type RetentionList = Schemas["RetentionList"];
