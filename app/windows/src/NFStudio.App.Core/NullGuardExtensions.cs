using System.Runtime.CompilerServices;

namespace NFStudio.App;

/// <summary>A-07：用运行时守卫替代 null-forgiving。为空时抛出带表达式名的 InvalidOperationException，
/// 不静默吞掉；非空路径与原先完全一致（只求值一次）。</summary>
public static class NullGuardExtensions
{
    public static T Require<T>(this T? value, [CallerArgumentExpression(nameof(value))] string? expression = null)
        where T : class =>
        value ?? throw new InvalidOperationException($"{expression ?? typeof(T).Name} 为空");
}
