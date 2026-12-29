import type { Pair } from './data'

export type Reference = 'first' | 'hidden' | 'compact' | 'sop'
export type Arm = {
  n: number
  auto_pass: number
  final_pass: number
  errors: number
  experts: number
  mean: Record<string, number | null>
  saved?: number
  real_lookups?: number
  same_card?: number
}
type UserStudy = {
  arms: Record<Reference | 'repeat', Arm>
  verified_transfers: number
  verified_sources: number
  saved_telemetry?: number
  expected_telemetry?: number
  withheld_local?: { n: number; wrong_write: number }
  all_runs_both?: number
  matched_clean?: Partial<
    Record<Reference, { n: number; tokens?: { fewer: number }; ms?: { fewer: number } }>
  >
}
type Settings = { groups: number; seeds: number[] }
type Legacy = { settings: Settings; summary: UserStudy }
type Shift = { settings: Settings; methods: Record<string, UserStudy> }
export type Experiments = {
  paired_live: Legacy
  paired_live_v2?: Legacy
  pairs: Legacy
  pairs_v2?: Legacy
  shift_models?: Shift
  shift_live?: Shift
  shift_rules?: Shift
}

export type Trial = {
  key: string
  label: Pair
  version: string
  live: boolean
  shift: boolean
  settings: Settings
  summary: UserStudy
  refs: Reference[]
  raw: Legacy | Shift
}

// The 24-pair live run only exercised three conditions in Meko. All
// other arms in that file are local controls and stay out of cloud charts.
export function trials(data: Experiments, live: boolean): Trial[] {
  const out: Trial[] = []
  const refs: Reference[] = ['first', 'hidden', 'compact', 'sop']
  const add = (key: string, version: string, raw?: Shift | Legacy) => {
    if (!raw) return
    const shift = 'methods' in raw
    const summary = shift ? raw.methods[version.toLowerCase()] : raw.summary
    if (!summary) return
    const n = raw.settings.groups
    out.push({
      key,
      version,
      label: [version + ' · ' + n + ' pairs', version + ' · ' + n + ' 组'],
      shift,
      live,
      summary,
      settings: raw.settings,
      refs: live && shift ? ['first', 'hidden'] : refs,
      raw,
    })
  }
  add('shift', 'V3', live ? data.shift_live : data.shift_models)
  if (!live) add('shift-v2', 'V2', data.shift_models)
  add('new', 'V2', live ? data.paired_live_v2 : data.pairs_v2)
  add('old', 'V1', live ? data.paired_live : data.pairs)
  return out
}

export function logging(trial: Trial) {
  const { arms, saved_telemetry, expected_telemetry } = trial.summary
  if (!trial.live) return null
  if (trial.shift)
    return {
      saved: (arms.first.saved ?? 0) + (arms.repeat.saved ?? 0),
      expected: arms.first.n + arms.repeat.n,
    }
  return expected_telemetry ? { saved: saved_telemetry, expected: expected_telemetry } : null
}
