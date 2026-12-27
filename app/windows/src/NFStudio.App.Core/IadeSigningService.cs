using System.Security.Cryptography;
using Org.BouncyCastle.Crypto.Parameters;
using Org.BouncyCastle.Crypto.Generators;
using Org.BouncyCastle.Crypto.Signers;
using Org.BouncyCastle.Pkcs;
using Org.BouncyCastle.X509;
using Org.BouncyCastle.Crypto.Utilities;
using Org.BouncyCastle.Security;
using System.Diagnostics.CodeAnalysis;

namespace NFStudio.App.Core;

/// <summary>本机 Ed25519 签名；只证明这些字节由本机钥匙签过，不是第三方身份。</summary>
public sealed class IadeSigningService
{
    private readonly string _keyDir;
    private readonly string _privateFile;
    private readonly string _publicFile;
    private readonly object _gate = new();
    private Ed25519PrivateKeyParameters? _private;
    private Ed25519PublicKeyParameters? _public;

    public IadeSigningService(string home)
    {
        _keyDir = Path.Combine(home, "iade", "keys");
        _privateFile = Path.Combine(_keyDir, "ed25519-private.pk8");
        _publicFile = Path.Combine(_keyDir, "ed25519-public.x509");
    }

    public string PublicKeyBase64()
    {
        Ensure();
        return Convert.ToBase64String(SubjectPublicKeyInfoFactory.CreateSubjectPublicKeyInfo(_public!).GetEncoded());
    }

    public string Fingerprint()
    {
        Ensure();
        return Convert.ToHexString(SHA256.HashData(_public.GetEncoded())).ToLowerInvariant();
    }

    /// <summary>SR-05：读取本机已有公钥（不生成/不落盘）；无公钥时返回 null。验签不得触发密钥创建。</summary>
    public string? ReadPublicKeyBase64()
    {
        lock (_gate)
        {
            if (_public is not null)
                return Convert.ToBase64String(SubjectPublicKeyInfoFactory.CreateSubjectPublicKeyInfo(_public).GetEncoded());
            if (!File.Exists(_publicFile) || !File.Exists(_privateFile)) return null;
            try
            {
                var pub = PublicKeyFactory.CreateKey(File.ReadAllBytes(_publicFile)) as Ed25519PublicKeyParameters;
                return pub is null ? null : Convert.ToBase64String(SubjectPublicKeyInfoFactory.CreateSubjectPublicKeyInfo(pub).GetEncoded());
            }
            catch
            {
                return null;
            }
        }
    }

    /// <summary>SR-05：公钥指纹（raw 32 字节公钥的 sha256 小写 hex）。</summary>
    public static string? FingerprintOf(string? publicKeyBase64)
    {
        if (string.IsNullOrWhiteSpace(publicKeyBase64)) return null;
        try
        {
            if (PublicKeyFactory.CreateKey(Convert.FromBase64String(publicKeyBase64)) is not Ed25519PublicKeyParameters pub) return null;
            return Convert.ToHexString(SHA256.HashData(pub.GetEncoded())).ToLowerInvariant();
        }
        catch
        {
            return null;
        }
    }

    public string Sign(byte[] payload)
    {
        Ensure();
        var signer = new Ed25519Signer();
        signer.Init(true, _private);
        signer.BlockUpdate(payload, 0, payload.Length);
        return Convert.ToBase64String(signer.GenerateSignature());
    }

    public bool Verify(byte[] payload, string signatureBase64, string publicKeyBase64)
    {
        try
        {
            var publicKey = PublicKeyFactory.CreateKey(Convert.FromBase64String(publicKeyBase64)) as Ed25519PublicKeyParameters;
            if (publicKey is null) return false;
            var signer = new Ed25519Signer();
            signer.Init(false, publicKey);
            signer.BlockUpdate(payload, 0, payload.Length);
            return signer.VerifySignature(Convert.FromBase64String(signatureBase64));
        }
        catch
        {
            return false;
        }
    }

    [MemberNotNull(nameof(_public), nameof(_private))]
    private void Ensure()
    {
        lock (_gate)
        {
            EnsureLocked();
        }
    }

    /// <summary>SR-11：收紧 iade/keys 目录 ACL（断开继承、仅当前用户），之后核心在该目录生成的新文件也继承受限 ACL。</summary>
    public static void HardenKeyDirectory(string home)
    {
        if (!OperatingSystem.IsWindows()) return;
        var dir = Path.Combine(home, "iade", "keys");
        Directory.CreateDirectory(dir);
        try
        {
            var di = new DirectoryInfo(dir);
            var security = di.GetAccessControl();
            security.SetAccessRuleProtection(true, false);
            var user = System.Security.Principal.WindowsIdentity.GetCurrent().User;
            if (user is not null)
                security.AddAccessRule(new System.Security.AccessControl.FileSystemAccessRule(
                    user, System.Security.AccessControl.FileSystemRights.FullControl,
                    System.Security.AccessControl.InheritanceFlags.ContainerInherit | System.Security.AccessControl.InheritanceFlags.ObjectInherit,
                    System.Security.AccessControl.PropagationFlags.None, System.Security.AccessControl.AccessControlType.Allow));
            di.SetAccessControl(security);
        }
        catch (Exception ex)
        {
            throw new InvalidOperationException(CoreUxText.Get("UxCode_CoreB_IadeSigning_001") + ex.Message, ex);
        }
    }

    [MemberNotNull(nameof(_public), nameof(_private))]
    private void EnsureLocked()
    {
        if (_private is not null && _public is not null) return;
        Directory.CreateDirectory(_keyDir);
        HardenKeyDirectory(Path.GetDirectoryName(Path.GetDirectoryName(_keyDir)).Require());
        var privateExists = File.Exists(_privateFile);
        var publicExists = File.Exists(_publicFile);
        if (privateExists || publicExists)
        {
            if (!privateExists || !publicExists)
                throw new InvalidOperationException(
                    CoreUxText.Get("UxCode_CoreB_IadeSigning_002"));
            try
            {
                _private = PrivateKeyFactory.CreateKey(File.ReadAllBytes(_privateFile)) as Ed25519PrivateKeyParameters;
                _public = PublicKeyFactory.CreateKey(File.ReadAllBytes(_publicFile)) as Ed25519PublicKeyParameters;
            }
            catch (Exception ex)
            {
                _private = null;
                _public = null;
                throw new InvalidOperationException(CoreUxText.Get("UxCode_CoreB_IadeSigning_003") + ex.Message, ex);
            }
            if (_private is null || _public is null)
            {
                _private = null;
                _public = null;
                throw new InvalidOperationException(CoreUxText.Get("UxCode_CoreB_IadeSigning_004"));
            }
            if (!_private.GeneratePublicKey().GetEncoded().SequenceEqual(_public.GetEncoded()))
            {
                _private = null;
                _public = null;
                throw new InvalidOperationException(CoreUxText.Get("UxCode_CoreB_IadeSigning_005"));
            }
            HardenPrivateKey();
            return;
        }
        var random = new SecureRandom();
        var generator = new Ed25519KeyPairGenerator();
        generator.Init(new Ed25519KeyGenerationParameters(random));
        var pair = generator.GenerateKeyPair();
        _private = (Ed25519PrivateKeyParameters)pair.Private;
        _public = (Ed25519PublicKeyParameters)pair.Public;
        // SR-22：私钥/公钥都走唯一临时文件 → 原子 rename；私钥在 rename 前已收紧 ACL。
        var privateTmp = Path.Combine(_keyDir, ".ed25519-private." + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllBytes(privateTmp, PrivateKeyInfoFactory.CreatePrivateKeyInfo(_private).GetEncoded());
            HardenFile(privateTmp);
            File.Move(privateTmp, _privateFile, false);
        }
        finally
        {
            try { if (File.Exists(privateTmp)) File.Delete(privateTmp); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        AtomicFile.WriteAllBytes(_publicFile, SubjectPublicKeyInfoFactory.CreateSubjectPublicKeyInfo(_public).GetEncoded());
    }

    private void HardenPrivateKey()
    {
        if (!OperatingSystem.IsWindows()) return;
        HardenFile(_privateFile);
    }

    private static void HardenFile(string path)
    {
        if (!OperatingSystem.IsWindows()) return;
        try
        {
            var info = new FileInfo(path);
            var security = info.GetAccessControl();
            security.SetAccessRuleProtection(true, false);
            var user = System.Security.Principal.WindowsIdentity.GetCurrent().User;
            if (user is not null)
                security.AddAccessRule(new System.Security.AccessControl.FileSystemAccessRule(
                    user,
                    System.Security.AccessControl.FileSystemRights.FullControl,
                    System.Security.AccessControl.AccessControlType.Allow));
            info.SetAccessControl(security);
        }
        catch (Exception ex)
        {
            // SR-11：不再吞异常；无法收紧 ACL 时不在未保护状态下继续签名/生成。
            throw new InvalidOperationException(CoreUxText.Get("UxCode_CoreB_IadeSigning_006") + ex.Message, ex);
        }
    }
}
