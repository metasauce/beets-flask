import SwaggerUI from 'swagger-ui-react';
import { Box } from '@mui/material';

import { OpenAPISpec } from '@/api/apiDocs';

import 'swagger-ui-react/swagger-ui.css';
import './swagger.scss';

/** Swagger UI builds relative operation URLs from the `/api_v1` server entry;
 * strip the mount so our fetch wrapper adds it back exactly once. */
function keepLocalApiPath(
    req: Record<string, unknown>
): Record<string, unknown> {
    if (typeof req.url === 'string' && req.url.startsWith('/api_v1/')) {
        req.url = req.url.slice('/api_v1'.length);
    }
    return req;
}

export default function SwaggerViewer({ spec }: { spec: OpenAPISpec }) {
    return (
        <Box
            className="beets-swagger"
            sx={(theme) => ({
                '--swagger-primary': theme.palette.primary.main,
                '--swagger-primary-light': theme.palette.primary.light,
                '--swagger-secondary': theme.palette.secondary.main,
                '--swagger-text': theme.palette.text.primary,
                '--swagger-muted': theme.palette.text.secondary,
                '--swagger-paper': theme.palette.background.paper,
                '--swagger-background': theme.palette.background.default,
                '--sui-color-json-schema-dark-background':
                    theme.palette.background.paper,
                '--sui-color-json-schema-dark-text': theme.palette.text.primary,
                '--sui-color-json-schema-dark-muted':
                    theme.palette.text.secondary,
                '--sui-color-json-schema-dark-prop-type':
                    theme.palette.primary.light,
                '--sui-color-json-schema-dark-link':
                    theme.palette.secondary.main,
                '--sui-color-json-schema-dark-warning':
                    theme.palette.error.main,
            })}
        >
            <SwaggerUI
                spec={spec}
                docExpansion="list"
                defaultModelExpandDepth={0}
                defaultModelsExpandDepth={0}
                deepLinking
                displayRequestDuration
                filter
                requestInterceptor={keepLocalApiPath}
            />
        </Box>
    );
}
