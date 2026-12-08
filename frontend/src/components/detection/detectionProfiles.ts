export interface DetectionOperatorProfile {
  id: string
  displayName: string
  modelAssetId: string
  confidenceThreshold: number
  independentTestProven: boolean
  precision: number
  recall: number
  f1: number
  positiveSampleCount: number
  maxBackgroundDetections: number
  backgroundSampleCount: number
  backgroundGate: string
  evidenceReference: string
  validationScope: string
  description: string
  limitationMessage: string
}

// Every number below is a value recorded in docs/CODEX_EXECUTION_LOG.md for
// this exact model, tile size, overlap and threshold. Publishing a figure the
// evidence record does not contain is the one thing an operator cannot check,
// so tests/test_detection_profile_metrics_are_traceable.py refuses it.
export const DETECTION_OPERATOR_PROFILES: DetectionOperatorProfile[] = [
  {
    id: 'small-building-balanced-review',
    displayName: 'Aanbevolen controleprofiel kleine gebouwen',
    modelAssetId: 'geointel-building-yolov8s-smallbld-minpx3-img640-ft30-pt',
    confidenceThreshold: 0.15,
    independentTestProven: false,
    precision: 0.5898197518,
    recall: 0.5769921004,
    f1: 0.5824578632,
    positiveSampleCount: 7,
    maxBackgroundDetections: 0,
    backgroundSampleCount: 3,
    backgroundGate: 'strikte lege-poort (Postel, Lommel, Arendonk)',
    evidenceReference: 'promotierapport smallbld-minpx3-img640-ft30 | tegel 512 | overlap 64 | drempel 0.15',
    validationScope: 'historische operatorcontrole in Mol en de Kempen; ruimtelijke onafhankelijkheid niet bewezen',
    description:
      'Historisch controleprofiel met een evenwicht tussen gevonden en gemiste kleine gebouwen. Gebruik dit als startpunt voor lokale QA, niet als vrijgavebewijs.',
    limitationMessage:
      'Slechts drie pure-achtergrondbeelden en geen onafhankelijke hold-out ondersteunen deze historische meting. Dit profiel ruilt precisie in voor dekking: het vindt meer kleine gebouwen dan het vorige, maar levert een hogere controlelast op. Postel bleef het moeilijkste gebied; behandel elke detectie als controlekandidaat en niet als grondwaarheid.',
  },
  {
    id: 'expanded-balanced-review',
    displayName: 'Voorgaand gebalanceerd controleprofiel',
    modelAssetId: 'geointel-building-yolov8s-aoi1024expandedminpx4vis035e50-pt',
    confidenceThreshold: 0.15,
    independentTestProven: false,
    precision: 0.6470590036,
    recall: 0.4699913837,
    f1: 0.5432865391,
    positiveSampleCount: 7,
    maxBackgroundDetections: 0,
    backgroundSampleCount: 3,
    backgroundGate: 'strikte lege-poort (Postel, Lommel, Arendonk)',
    evidenceReference: 'zeven-AOI positieve matrix aoi1024expandedminpx4vis035e50 | tegel 512 | overlap 64 | drempel 0.15',
    validationScope: 'historische operatorcontrole in Mol en de Kempen; ruimtelijke onafhankelijkheid niet bewezen',
    description: 'Historisch profiel voor lokale controles waarbij minder foutieve vondsten belangrijker zijn dan maximale dekking.',
    limitationMessage:
      'Dit profiel vond historisch minder onterechte objecten, maar miste meer kleine gebouwen. De meting is geen onafhankelijke productbenchmark.',
  },
  {
    id: 'conservative-review',
    displayName: 'Conservatief controleprofiel',
    modelAssetId: 'geointel-building-yolov8s-aoi1024bg512r3e50-pt',
    confidenceThreshold: 0.35,
    independentTestProven: false,
    precision: 0.840006,
    recall: 0.202135,
    f1: 0.32086574003576274,
    positiveSampleCount: 7,
    maxBackgroundDetections: 55,
    backgroundSampleCount: 9,
    backgroundGate: 'hard-negative matrix (negen monsters, 198 detecties in totaal)',
    evidenceReference: 'conservatieve zeven-AOI matrix + negen-monster hard-negative matrix aoi1024bg512r3e50 | drempel 0.35',
    validationScope: 'historische operatorcontrole in Mol en de Kempen; ruimtelijke onafhankelijkheid niet bewezen',
    description: 'Historisch profiel voor lokale controles waarbij zo weinig mogelijk foutieve vondsten zwaarder wegen dan volledige dekking.',
    limitationMessage:
      'De historische precisie gaat samen met zeer lage herkenningsgraad. De hoge precisie geldt binnen bebouwde AOI-gebieden: op de negen hard-negative monsters produceerde dit profiel nog 198 achtergronddetecties, met 55 in het zwaarste monster. Resultaten blijven controlebewijs en geen automatische waarheid of releasebewijs.',
  },
]
