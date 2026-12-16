import { queryOptions } from '@tanstack/react-query';

import { HTTPError } from '@/api/common';

export interface OpenAPISpec {
    openapi?: string;
    info?: {
        title?: string;
        description?: string;
        version?: string;
    };
    [key: string]: unknown;
}

export const openapiSpecQueryOptions = () =>
    queryOptions({
        queryKey: ['openapi-spec'],
        queryFn: async (): Promise<OpenAPISpec> => {
            const response = await fetch('/openapi.json');
            const spec: unknown = await response.json();
            if (
                typeof spec !== 'object' ||
                spec === null ||
                Array.isArray(spec)
            ) {
                throw new HTTPError(
                    'OpenAPI spec is not a JSON object',
                    response.status
                );
            }
            return spec as OpenAPISpec;
        },
        staleTime: 5 * 60_000,
    });
