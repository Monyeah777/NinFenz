using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Dataset;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class DatasetCall<T> where T : class
{
    public DatasetCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：DatasetPage 的 typed view model。页面只调用它；它负责 typed 草稿 → 核心请求与核心响应 → typed view。</summary>
public sealed class DatasetPageViewModel
{
    private readonly DatasetService _service;

    public DatasetPageViewModel(DatasetService service) { _service = service; }

    public string Root => _service.Root;

    private static DatasetCall<T> Read<T>(CoreResponse response) where T : class =>
        new(DatasetJson.Read<T>(response), response);

    public DatasetCall<DatasetContractListView> ContractList()
    {
        var response = _service.ContractList();
        return new DatasetCall<DatasetContractListView>(DatasetViewParser.ContractList(response), response);
    }

    public DatasetCall<DatasetContractShowView> ContractShow(string id, string? version = null)
    {
        var response = _service.ContractShow(id, version);
        return Read<DatasetContractShowView>(response);
    }

    public DatasetCall<DatasetContractCheckView> ContractValidate(DatasetContractDraft draft) =>
        Read<DatasetContractCheckView>(_service.ContractValidate(DatasetJson.ToObject(draft)));

    public DatasetCall<DatasetContractRegisterView> ContractRegister(DatasetContractDraft draft, bool confirm) =>
        Read<DatasetContractRegisterView>(_service.ContractRegister(DatasetJson.ToObject(draft), confirm));

    public DatasetCall<DatasetDataCheckView> ValidateDataWithDraft(DatasetContractDraft draft, string text, string format, string sourceName, string? slot) =>
        Read<DatasetDataCheckView>(_service.ValidateDataWithContract(DatasetJson.ToObject(draft), text, format, sourceName, slot));

    public DatasetCall<DatasetDataCheckView> ValidateData(string contractId, string text, string format, string sourceName, string? slot, string? contractVersion) =>
        Read<DatasetDataCheckView>(_service.ValidateData(contractId, text, format, sourceName, slot, contractVersion));

    public DatasetCall<DatasetImportView> Import(string contractId, string text, string format, string sourceName, string slot, bool confirm) =>
        Read<DatasetImportView>(_service.Import(contractId, text, format, sourceName, slot, confirm));

    public DatasetCall<DatasetListView> DatasetList()
    {
        var response = _service.DatasetList();
        return new DatasetCall<DatasetListView>(DatasetViewParser.DatasetList(response), response);
    }

    public DatasetCall<DatasetShowView> DatasetShow(string id) => Read<DatasetShowView>(_service.DatasetShow(id));

    public DatasetCall<DatasetVerifyView> DatasetVerify(string id) => Read<DatasetVerifyView>(_service.DatasetVerify(id));

    public DatasetCall<DatasetSlotListView> SlotList()
    {
        var response = _service.SlotList();
        return new DatasetCall<DatasetSlotListView>(DatasetViewParser.SlotList(response), response);
    }

    public DatasetCall<DatasetSlotShowView> SlotShow(string slot) => Read<DatasetSlotShowView>(_service.SlotShow(slot));

    public DatasetCall<DatasetSlotSaveView> SlotSave(string slot, string contractId, string? datasetId, bool confirm,
        string? contractVersion = null, string? title = null) =>
        Read<DatasetSlotSaveView>(_service.SlotSave(slot, contractId, datasetId, confirm, contractVersion, title));

    public DatasetCall<DatasetBindingCheckView> BindingValidate(DatasetBindingDraft draft) =>
        Read<DatasetBindingCheckView>(_service.BindingValidate(DatasetJson.ToObject(draft)));

    public DatasetCall<DatasetBindingSaveView> BindingSave(DatasetBindingDraft draft, bool confirm) =>
        Read<DatasetBindingSaveView>(_service.BindingSave(DatasetJson.ToObject(draft), confirm));

    public DatasetCall<DatasetBindingListView> BindingList()
    {
        var response = _service.BindingList();
        return new DatasetCall<DatasetBindingListView>(DatasetViewParser.BindingList(response), response);
    }

    public DatasetCall<DatasetBindingShowView> BindingShow(string id) => Read<DatasetBindingShowView>(_service.BindingShow(id));

    public DatasetCall<DatasetSwapPreviewView> SwapPreview(string slot, string datasetId) =>
        Read<DatasetSwapPreviewView>(_service.SwapPreview(slot, datasetId));

    public DatasetCall<DatasetSwapApplyView> SwapApply(string slot, string datasetId, bool confirm) =>
        Read<DatasetSwapApplyView>(_service.SwapApply(slot, datasetId, confirm));

    public DatasetCall<DatasetReassembleView> Reassemble(string slot, string? datasetId, string[]? bindingIds, string? compareToDatasetId) =>
        Read<DatasetReassembleView>(_service.Reassemble(slot, datasetId, bindingIds, compareToDatasetId));

    public DatasetCall<DatasetOutputSaveView> OutputSave(string slot, string? datasetId, string[]? bindingIds, string? outRel, bool confirm) =>
        Read<DatasetOutputSaveView>(_service.OutputSave(slot, datasetId, bindingIds, outRel, confirm));

    public DatasetCall<DatasetManifestView> Manifest() => Read<DatasetManifestView>(_service.Manifest());
}
