using System.Text;
using Windows.Data.Pdf;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

// nf-ocr：用 Windows 自带 OCR（Windows.Media.Ocr）把图片/PDF 转成纯文本。
// 约定：最后一个参数是文件路径，stdout 输出文本，stderr 输出诊断；退出码非 0 表示失败。
// 这是 NF 的「外部 OCR 适配器」的默认实现，核心通过 NF_APP_OCR_CMD 调用它。

if (args.Length >= 1 && args[0] == "--languages")
{
    foreach (var language in OcrEngine.AvailableRecognizerLanguages)
        Console.WriteLine(language.LanguageTag + "\t" + language.DisplayName);
    return 0;
}

if (args.Length == 0)
{
    Console.Error.WriteLine("usage: nf-ocr [--languages] <image|pdf>");
    return 2;
}

var path = Path.GetFullPath(args[0]);
if (!File.Exists(path))
{
    Console.Error.WriteLine("missing file: " + path);
    return 2;
}
var engine = OcrEngine.TryCreateFromUserProfileLanguages()
    ?? OcrEngine.TryCreateFromLanguage(new Windows.Globalization.Language("en-US"));
if (engine is null)
{
    Console.Error.WriteLine("no OCR language available on this system");
    return 3;
}

try
{
    var text = path.EndsWith(".pdf", StringComparison.OrdinalIgnoreCase)
        ? await OcrPdf(path, engine)
        : await OcrImage(path, engine);
    if (string.IsNullOrWhiteSpace(text))
    {
        Console.Error.WriteLine("no text recognized");
        return 4;
    }
    Console.Out.Write(text);
    return 0;
}
catch (Exception ex)
{
    Console.Error.WriteLine(ex.Message);
    return 5;
}

static async Task<string> OcrImage(string path, OcrEngine engine)
{
    using var file = File.OpenRead(path);
    using var stream = file.AsRandomAccessStream();
    var decoder = await BitmapDecoder.CreateAsync(stream);
    using var bitmap = await decoder.GetSoftwareBitmapAsync();
    var result = await engine.RecognizeAsync(bitmap);
    return string.Join("\n", result.Lines.Select(l => l.Text));
}

static async Task<string> OcrPdf(string path, OcrEngine engine)
{
    using var file = File.OpenRead(path);
    using var stream = file.AsRandomAccessStream();
    var document = await PdfDocument.LoadFromStreamAsync(stream);
    var builder = new StringBuilder();
    for (uint i = 0; i < document.PageCount && i < 20; i++)
    {
        var page = document.GetPage(i);
        using var pageStream = new InMemoryRandomAccessStream();
        await page.RenderToStreamAsync(pageStream);
        var decoder = await BitmapDecoder.CreateAsync(pageStream);
        using var bitmap = await decoder.GetSoftwareBitmapAsync();
        var result = await engine.RecognizeAsync(bitmap);
        foreach (var line in result.Lines) builder.AppendLine(line.Text);
    }
    return builder.ToString().Trim();
}
