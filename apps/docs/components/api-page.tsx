'use client';

import { createOpenAPIPage } from 'fumadocs-openapi/ui';
import { createCodeUsageGeneratorRegistry } from 'fumadocs-openapi/requests/generators';
import { registerDefault } from 'fumadocs-openapi/requests/generators/all';

const codeUsages = createCodeUsageGeneratorRegistry();
registerDefault(codeUsages);

// The playground stays off: it would ask for the private X-API-Key on a public
// site and keep it in localStorage, and the contract declares no server to
// send the request to.
export const OpenAPIPage = createOpenAPIPage({
  codeUsages,
  playground: { enabled: false },
});
