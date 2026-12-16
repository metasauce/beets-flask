import { lazy, Suspense } from 'react';
import {
    alpha,
    Box,
    Chip,
    Link,
    Stack,
    Typography,
    useTheme,
} from '@mui/material';
import { useSuspenseQuery } from '@tanstack/react-query';
import { createFileRoute } from '@tanstack/react-router';

import { openapiSpecQueryOptions } from '@/api/apiDocs';
import { LoadingSmall } from '@/components/common/loading';
import { PageWrapper } from '@/components/common/page';

const SwaggerViewer = lazy(() => import('@/components/api-docs/swagger'));
const JSON_API_SPEC = 'JSON:API specification';

function withJsonApiLink(paragraph: string) {
    const parts = paragraph.split(JSON_API_SPEC);
    if (parts.length < 2) {
        return paragraph;
    }
    return (
        <>
            {parts[0]}
            <Link
                href="https://jsonapi.org/format/"
                target="_blank"
                rel="noopener noreferrer"
            >
                {JSON_API_SPEC}
            </Link>
            {parts[1]}
        </>
    );
}

export const Route = createFileRoute('/api-docs')({
    component: ApiDocs,
    loader: ({ context: { queryClient } }) =>
        queryClient.ensureQueryData(openapiSpecQueryOptions()),
    pendingComponent: ApiDocsPending,
});

function ApiDocsPending() {
    const theme = useTheme();

    return (
        <Box
            sx={{
                display: 'flex',
                justifyContent: 'center',
                paddingY: 2,
            }}
        >
            <LoadingSmall noteColor={theme.palette.secondary.main} />
        </Box>
    );
}

function ApiDocs() {
    const { data: spec } = useSuspenseQuery(openapiSpecQueryOptions());
    const title = spec.info?.title ?? 'Beets-Flask API';
    const version = spec.info?.version;
    const description = spec.info?.description;
    const oasVersion = spec.openapi?.split('.').slice(0, 2).join('.');

    return (
        <PageWrapper
            sx={{
                padding: 2,
                display: 'flex',
                flexDirection: 'column',
                gap: 2,
            }}
        >
            <Stack spacing={0.5} sx={{ paddingTop: 1 }}>
                <Stack
                    direction="row"
                    spacing={1}
                    useFlexGap
                    sx={{ alignItems: 'center', flexWrap: 'wrap' }}
                >
                    <Typography component="h1" variant="h4" fontWeight={600}>
                        {title}
                    </Typography>
                    {version && (
                        <Chip
                            component="a"
                            href="/api_v1/openapi.json"
                            target="_blank"
                            rel="noopener noreferrer"
                            title="Open raw OpenAPI JSON"
                            label={version}
                            size="small"
                            clickable
                            sx={(theme) => ({
                                backgroundColor: alpha(
                                    theme.palette.primary.main,
                                    0.16
                                ),
                                border: `1px solid ${alpha(theme.palette.primary.main, 0.4)}`,
                                color: theme.palette.primary.light,
                                fontWeight: 600,
                                textDecoration: 'none',
                                '& .MuiChip-label': { px: 1 },
                                '&:hover': {
                                    backgroundColor: alpha(
                                        theme.palette.primary.main,
                                        0.26
                                    ),
                                },
                            })}
                        />
                    )}
                    {oasVersion && (
                        <Chip
                            label={`OAS ${oasVersion}`}
                            size="small"
                            sx={(theme) => ({
                                backgroundColor: alpha(
                                    theme.palette.secondary.main,
                                    0.12
                                ),
                                border: `1px solid ${alpha(theme.palette.secondary.main, 0.35)}`,
                                color: theme.palette.secondary.main,
                                fontWeight: 600,
                                '& .MuiChip-label': { px: 1 },
                            })}
                        />
                    )}
                </Stack>
                <Stack spacing={1}>
                    {(
                        description ??
                        'HTTP API for the Beets-Flask music library.'
                    )
                        .split('\n\n')
                        .map((paragraph, index) => (
                            <Typography
                                key={paragraph}
                                variant="body2"
                                color="text.secondary"
                            >
                                {index === 0 ? (
                                    <>
                                        {paragraph} Download the{' '}
                                        <Link
                                            href="/api_v1/openapi.json"
                                            download="openapi.json"
                                        >
                                            OpenAPI JSON
                                        </Link>{' '}
                                        to explore the schema offline or from
                                        another client.
                                    </>
                                ) : (
                                    withJsonApiLink(paragraph)
                                )}
                            </Typography>
                        ))}
                </Stack>
            </Stack>
            <Suspense fallback={<ApiDocsPending />}>
                <SwaggerViewer spec={spec} />
            </Suspense>
        </PageWrapper>
    );
}
