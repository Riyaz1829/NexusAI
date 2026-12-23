/**
 * "About Me" content for the About Us page — edited by the project owner only.
 *
 * Every field starts empty on purpose: NexusAI never invents personal details, employment history,
 * qualifications, achievements, certifications or links. Fill in only verified information you are
 * happy to publish. Empty fields are shown as "not provided" rather than with made-up text.
 */
export interface OwnerProfile {
  name: string | null
  role: string | null
  location: string | null
  bio: string[]               // paragraphs
  focus: string[]             // areas of interest / expertise you want to list
  contact: { label: string; href: string }[]  // e.g. { label: 'GitHub', href: 'https://github.com/<you>' }
}

export const ownerProfile: OwnerProfile = {
  name: null,
  role: null,
  location: null,
  bio: [],
  focus: [],
  contact: [],
}
