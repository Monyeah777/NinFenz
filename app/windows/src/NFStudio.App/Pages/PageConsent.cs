using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;

namespace NFStudio.App.Pages;

internal static class PageConsent
{
    private static readonly Dictionary<string, string[]> Inputs = new()
    {
        [nameof(OrderDetailPage)] = new[] { "ReproConfirmGatesCheck ReproOutDirBox ReproBundlePathBox", "LockConfirmCheck LockUpgradesList LockPackagesList" },
        [nameof(AssemblyViewPage)] = new[] { "ConfirmCheck OrderIdBox InputList RecipeList RunList ArtifactList DeliveryList ActionsList ActionTemplateText TaskKindBox TaskTitleBox" },
        [nameof(PointPage)] = new[] { "ConfirmCheck PointsList NewTitleBox NewStatementBox NewLabelsBox NewSourceBox EditStatementBox ByBox" },
        [nameof(NumberPage)] = new[] { "ConfirmCheck NumberList NameBox SlotBox DatasetIdBox OpBox ColumnBox WhereBox SecondOpBox SecondColumnBox SecondWhereBox TimeColumnBox GrainBox OffsetBox UniquePeriodCheck RoundDecimalsBox RoundModeBox PrecisionDecimalsBox PrecisionScaleBox PrecisionRoundingBox PrecisionGroupingCheck MarkdownTemplateBox OutDirBox QuantityValueBox QuantityUnitBox QuantityDecimalsBox QuantityRoundingBox QuantityScaleBox QuantityLocaleBox" },
        [nameof(LengthPage)] = new[] { "ConfirmCheck SpecPathBox SlotIdBox UnitBox MinBox MaxBox ClearCheck" },
        [nameof(RecipePage)] = new[] { "UpgradeConfirmCheck UpgradeList UpgradeOrderIdBox UpgradeRevisionBox UpgradeParametersBox UpgradePlanPathBox UpgradeInventoryPathBox UpgradeExpectedDigestBox" },
        [nameof(ComboWorkbenchPage)] = new[] { "ConfirmEditCheck NameBox PacksList ModulesList AssetsList RevisionBox", "CompatAckCheck RevisionBox CompatReportIdBox", "ConfirmWriteCheck PackageNameBox RevisionBox", "ConfirmOrderCheck OrderIdBox TitleBox PatchPathBox RevisionBox" },
        [nameof(InductionPage)] = new[] { "ConfirmApplyCheck SamplesBox TitleBox ProposalEditBox NameBox KindBox RequiredCheck ExamplesBox LabelBox LevelBox FromLibraryCheck" },
        [nameof(RecordingPage)] = new[] { "ConfirmSaveCheck TitleBox OrderIdBox SlotsBox ReviewLabelBox ReviewValueBox" },
        [nameof(ReflowPage)] = new[] { "ConfirmApplyCheck OrderIdBox RunBox SdirBox RangeStartBox RangeEndBox RoleBox SlotNameBox SlotIdBox SlotKindBox SlotRequiredCheck SlotExampleBox SlotConstraintsBox AssetKindBox AssetNameBox LicenseBox SourceLabelBox LandingBox AppliesToBox ConstraintOpBox ConstraintValueBox SeverityBox FromLibraryCheck" },
        [nameof(MyActionsPage)] = new[] { "ConfirmCheck ActionsList IdBox VersionBox SpecBox ExpectedVersionBox ParamsBox" },
        [nameof(DomainPackWizardPage)] = new[] { "InstallConfirmCheck PackIdBox VersionBox FilePathBox FileContentBox DraftsList" },
        [nameof(PackageSourcePage)] = new[] { "ConfirmCheck SourceBox TrustBox IdBox VersionBox InstalledList SourceList", "AckDependentsCheck IdBox VersionBox InstalledList" },
        [nameof(MigrationPage)] = new[] { "ConfirmBox FromBox ToBox DocBox" },
        [nameof(ObjectModelerPage)] = new[] { "ConfirmCheck TypeList TypeIdBox TypeTitleBox TypeVersionBox TypeDescBox FieldNameBox FieldLabelBox FieldTypeBox FieldRequiredCheck FieldDefaultBox FieldEnumBox FieldRefKindBox FieldRefTypeBox InstanceTypeBox InstanceIdBox UpgradeCheck DeferRefsCheck ExportOutBox" },
        [nameof(DatasetPage)] = new[] { "ConfirmCheck ContractIdBox ContractTitleBox ContractVersionBox ContractPrimaryKeyBox ContractColumnsBox DataFileBox DataFormatBox DataSlotBox DataTextBox SlotTitleBox SlotDatasetBox BindingIdBox BindingKindBox BindingRefBox BindingColumnsBox BindingRowsModeBox BindingRowsValueBox BindingTemplateBox BindingXBox BindingYBox BindingSeriesBox BindingLabelBox SwapDatasetBox OutputOutBox DatasetList SlotList BindingList" },
        [nameof(MappingPage)] = new[] { "ConfirmCheck MappingIdBox MappingVersionBox MappingJsonBox SlotBox FormatBox SourceNameBox DefaultMappingIdBox DefaultMappingVersionBox DataTextBox OrderIdBox DatasetIdBox" },
        [nameof(VariablesPage)] = new[] { "WriteConfirmCheck VarsBox AtBox IdBox RunDirBox" },
        [nameof(InputLockPage)] = new[] { "SaveConfirmCheck OrderIdBox FromPathBox ToPathBox" },
        [nameof(ReferenceImpactPage)] = new[] { "SaveConfirmCheck TargetKindBox TargetIdBox VersionBox DigestBox ScopeBox OutPathBox" },
        [nameof(ImpactPage)] = new[] { "ApplyConfirmCheck KindBox TargetBox OldDigestBox NewDigestBox ReportIdBox", "SaveConfirmCheck KindBox TargetBox OldDigestBox NewDigestBox ReportIdBox" },
        [nameof(StalePage)] = new[] { "ConfirmCheck StaleList BlockerList ByBox" },
        [nameof(EnvironmentPage)] = new[] { "SaveConfirmCheck LocaleBox TimezoneBox OrderIdBox AlignBaselineCheck EnvIdBox" },
        [nameof(ProjectionPage)] = new[] { "ConfirmBox IdBox ProjectionList SourceList PlacementList PrefixBox SuffixBox LabelBox EmphasisBox" },
        [nameof(CardPage)] = new[] { "ConfirmBox DeckIdBox DeckList CardList TitleBox BodyBox PrefixBox SuffixBox EmphasisBox" },
        [nameof(QaPage)] = new[] { "ConfirmBox SetIdBox SetList ItemList QuestionBox AnswerBox NoteBox" },
        [nameof(ConsistencyPage)] = new[] { "ConfirmBox PolicyIdBox DeckIdBox QaSetIdBox UnitList MismatchList" },
        [nameof(DiffPage)] = new[] { "SaveConfirmCheck FromBox ToBox ReportIdBox", "AcceptConfirmCheck FromBox ToBox ReportIdBox AcceptSideBox" },
        [nameof(RebuildPage)] = new[] { "SaveConfirmCheck OrderIdBox ReportIdBox" },
        [nameof(RegressionPage)] = new[] { "SaveConfirmCheck SuiteBox ChangedBox PackIdBox PackVersionBox RecipeIdBox ReportIdBox" },
        [nameof(CandidatesPage)] = new[] { "ConfirmCheckBox TargetBox OutputsBox ActorBox ModelProviderBox ModelNameBox ContextDigestBox TaskIdBox CandidateIdBox ReviseOutputBox" },
        [nameof(AiActionsPage)] = new[] { "ConfirmCheckBox KindBox TargetBox ArgsBox ActorBox ModelBox ProviderBox SessionBox GoalBox ActionIdBox SeqBox ToSeqBox" },
        [nameof(AiLedgerPage)] = new[] { "AppendConfirmCheck SourceKindBox SourceIdBox", "ExportConfirmCheck FormatBox OutPathBox RecordIdBox ObjectBox KindBox IdBox PathBox PathPrefixBox DigestBox TaskIdBox CandidateIdBox ActionIdBox" },
        [nameof(SlotTasksPage)] = new[] { "ConfirmCheckBox TaskBox TaskIdBox OutputBox ModelProviderBox ModelNameBox ModelIdBox" },
        [nameof(ReadingSetPage)] = new[] { "ConfirmCheck TaskIdBox NeedsBox IndexPathBox SavePathBox SetIdInputBox CitesBox" },
        [nameof(EvidenceGapPage)] = new[] { "ConfirmCheck CandidateIdBox SubmissionIdBox TextInputBox GapIdBox ClaimIdBox LedgerIdBox ReportIdBox" },
        [nameof(HumanConfirmPage)] = new[] { "ConfirmCheck SingleSubjectKindBox SingleSubjectIdBox SingleDigestBox PrincipalIdBox PrincipalNameBox PrincipalRoleBox BatchSubjectsBox BatchDigestsBox GateActionBox ConfirmationIdBox" },
        [nameof(ConstraintPage)] = new[] { "ConfirmCheck PackIdBox VersionBox OutputBox DisabledRulesBox TaskIdBox" },
        [nameof(ProtectionLockPage)] = new[] { "ConfirmCheck KindBox PathBox PointerBox LineStartBox LineEndBox CollectionBox SelectorIdBox DigestBox ByBox ByNameBox RoleBox IdBox ReleaseByBox ReleaseByNameBox ReleaseRoleBox" },
        [nameof(LocalModelPage)] = new[] { "ConfirmCheck RawConfigBox ProviderIdBox TaskIdBox CallIdBox RunIdBox" },
        [nameof(ProviderPage)] = new[] { "ConfirmCheck ProviderIdBox NeedsBox RequestBox PlanIdBox PlanJsonBox TaskIdBox RecipePathBox" },
        [nameof(OfflineTaskPackagePage)] = new[] { "ExportConfirmCheck TaskIdBox CallIdBox ExportOutBox", "ImportConfirmCheck ZipPathBox RunIdBox ResultPathBox", "ConfirmCheck ResultIdBox ConfirmByBox RunIdBox" },
        [nameof(TaskCenterPage)] = new[] { "ConfirmCheck TitleBox KindBox InputBox ContentBox PaceBox IdempotencyBox TaskIdBox ResumeCheck RetryKeyBox" },
        [nameof(WorkspaceBundlePage)] = new[] { "ExportConfirmCheck OrderIdBox ProjectIdBox ProjectNameBox ExportOutBox", "ImportConfirmCheck ImportZipBox BundleIdBox" },
        [nameof(PortablePage)] = new[] { "OverwriteBox RootBox ZipBox" },
        [nameof(PortGraphPage)] = new[] { "ConfirmCheck ReviewerBox CandidateList AssetIdBox LifecycleActionBox LifecycleNoteBox ImportRootBox ImportSourceBox ProvenancePathBox ContentLenBox ContractBox", "ExecConfirmCheck BucketBox PlanPathBox RequestsPathBox" },
    };

    public static void Attach(Page page)
    {
        if (!Inputs.TryGetValue(page.GetType().Name, out var rules)) return;
        foreach (var rule in rules)
        {
            var names = rule.Split(' ');
            if (page.FindName(names[0]) is not CheckBox consent) continue;
            foreach (var source in names.Skip(1))
            {
                if (page.FindName(source) is not Control control) continue;
                var property = control switch
                {
                    TextBox => TextBox.TextProperty,
                    Selector => Selector.SelectedIndexProperty,
                    ToggleButton => ToggleButton.IsCheckedProperty,
                    _ => null
                };
                if (property != null) control.RegisterPropertyChangedCallback(property, (_, _) => Clear(consent));
            }
        }
    }

    private static void Clear(CheckBox consent)
    {
        if (consent.IsChecked != true) return;
        consent.IsChecked = false;
        var hint = UxText.Get("UxCode_Polish_Reconfirm");
        AutomationProperties.SetHelpText(consent, hint);
        var peer = Microsoft.UI.Xaml.Automation.Peers.FrameworkElementAutomationPeer.FromElement(consent);
        peer?.RaiseNotificationEvent(Microsoft.UI.Xaml.Automation.Peers.AutomationNotificationKind.Other,
            Microsoft.UI.Xaml.Automation.Peers.AutomationNotificationProcessing.MostRecent, hint, "consent");
    }
}
