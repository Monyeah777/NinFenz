using System.Security.Cryptography;
using Org.BouncyCastle.Crypto.Parameters;
using Org.BouncyCastle.Crypto.Generators;
using Org.BouncyCastle.Crypto.Signers;
using Org.BouncyCastle.Pkcs;
using Org.BouncyCastle.X509;
using Org.BouncyCastle.Crypto.Utilities;
using Org.BouncyCastle.Security;

namespace NFStudio.App.Core;

/// <summary>本机 Ed25519 签名；只证明这些字节由本机钥匙签过，不是第三方身份。</summary>
public sealed class IadeSigningService
{
    private readonly string _keyDir;
    private readonly string _privateFile;
    private readonly string _publicFile;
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
        return Convert.ToHexString(SHA256.HashData(_public!.GetEncoded())).ToLowerInvariant();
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

    private void Ensure()
    {
        if (_private is not null && _public is not null) return;
        Directory.CreateDirectory(_keyDir);
        var privateExists = File.Exists(_privateFile);
        var publicExists = File.Exists(_publicFile);
        if (privateExists || publicExists)
        {
            if (!privateExists || !publicExists)
                throw new InvalidOperationException(
                    "IADE 密钥对不完整（缺私钥或公钥）；拒绝重新生成覆盖现有钥匙。请从备份恢复，或确认放弃旧回执后手工移走钥匙再初始化。");
            try
            {
                _private = PrivateKeyFactory.CreateKey(File.ReadAllBytes(_privateFile)) as Ed25519PrivateKeyParameters;
                _public = PublicKeyFactory.CreateKey(File.ReadAllBytes(_publicFile)) as Ed25519PublicKeyParameters;
            }
            catch (Exception ex)
            {
                _private = null;
                _public = null;
                throw new InvalidOperationException("IADE 密钥无法读取或已损坏；拒绝重新生成覆盖现有钥匙：" + ex.Message, ex);
            }
            if (_private is null || _public is null)
            {
                _private = null;
                _public = null;
                throw new InvalidOperationException("IADE 密钥格式不符；拒绝重新生成覆盖现有钥匙。");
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
        File.WriteAllBytes(_privateFile, PrivateKeyInfoFactory.CreatePrivateKeyInfo(_private).GetEncoded());
        File.WriteAllBytes(_publicFile, SubjectPublicKeyInfoFactory.CreateSubjectPublicKeyInfo(_public).GetEncoded());
        HardenPrivateKey();
    }

    private void HardenPrivateKey()
    {
        if (!OperatingSystem.IsWindows()) return;
        try
        {
            var info = new FileInfo(_privateFile);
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
        catch
        {
            // 权限受限时不阻塞；发布面需单独审计。
        }
    }
}
