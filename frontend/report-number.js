// Decimal text arithmetic for change descriptions, without binary rounding.
export function decimalSum(values) {
  const numbers=values.filter(value=>value!=null&&String(value).trim()!=='').map(value=>String(value).trim());
  if(!numbers.length||numbers.some(value=>!/^\d+(?:\.\d+)?$/.test(value)))return null;
  const parts=numbers.map(value=>value.split('.')),places=Math.max(...parts.map(([,fraction=''])=>fraction.length));
  const sum=parts.reduce((result,[whole,fraction=''])=>result+BigInt(whole+fraction.padEnd(places,'0')),BigInt(0));
  const digits=sum.toString().padStart(places+1,'0'),fraction=places?digits.slice(-places).replace(/0+$/,''):'';
  return (places?digits.slice(0,-places):digits)+(fraction?'.'+fraction:'');
}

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
