const names: Record<string, string> = {
  m4a1_silencer: 'M4A1-S', m4a1: 'M4A4', usp_silencer: 'USP-S',
  ak47: 'AK-47', galilar: 'GALIL AR', hkp2000: 'P2000', ssg08: 'SSG 08',
  scar20: 'SCAR-20', g3sg1: 'G3SG1', sg556: 'SG 553', cz75a: 'CZ75-AUTO',
  deagle: 'DEAGLE', desert_eagle: 'DEAGLE', inferno: '燃烧弹', hegrenade: '高爆手雷'
}
export function weaponName(weapon?: string | null) {
  const key = (weapon ?? '').trim().toLowerCase().replace(/^weapon_/, '').replace(/\s+/g, '_')
  return names[key] ?? key.replaceAll('_', ' ').toUpperCase()
}
