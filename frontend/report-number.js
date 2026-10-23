// Decimal text arithmetic for change descriptions, without binary rounding.
export function decimalDifference(current, original) {
  const parse=value=>{
    const match=String(value??'').match(/^(-?)(\d+)(?:\.(\d+))?$/);
    return match?{negative:match[1],whole:match[2],fraction:match[3]||''}:null;
  };
  const a=parse(current),b=parse(original);if(!a||!b)return null;
  const places=Math.max(a.fraction.length,b.fraction.length);
  const integer=n=>BigInt((n.negative||'')+n.whole+n.fraction.padEnd(places,'0'));
  const difference=integer(a)-integer(b),zero=BigInt(0),sign=difference<zero?'-':difference>zero?'+':'';
  const digits=(difference<zero?-difference:difference).toString().padStart(places+1,'0');
  const fraction=places?digits.slice(-places).replace(/0+$/,''):'';
  return sign+(places?digits.slice(0,-places):digits)+(fraction?'.'+fraction:'');
}
