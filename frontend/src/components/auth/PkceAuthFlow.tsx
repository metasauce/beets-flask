import { useEffect, useState } from 'react';
import { Button, TextField, Typography } from '@mui/material';
import { useMutation } from '@tanstack/react-query';

import { completeAuthMutationOptions } from '@/api/auth';

/** PKCE completion step: paste the redirect URL and exchange the code. */
export function PkceAuthFlow({
    provider,
    flowId,
    onClose,
}: {
    provider: string;
    flowId: string;
    onClose: () => void;
}) {
    const complete = useMutation(completeAuthMutationOptions(provider));
    const [redirectUrl, setRedirectUrl] = useState('');
    const authenticated = complete.data?.authenticated ?? false;

    useEffect(() => {
        if (authenticated) {
            onClose();
        }
    }, [authenticated, onClose]);

    const handleComplete = () => {
        complete.mutate({
            flow_id: flowId,
            redirect_url: redirectUrl.trim(),
        });
    };

    return (
        <>
            <ol start={3} style={{ margin: 0, paddingLeft: 20 }}>
                <li>
                    You will be redirected to a page that fails to load; copy
                    the full URL from the address bar.
                </li>
                <li>
                    Paste it into the field below and click
                    &quot;Complete&quot;.
                </li>
            </ol>
            <TextField
                fullWidth
                multiline
                minRows={3}
                label="Redirect URL"
                placeholder="https://localhost/?code=...&state=..."
                value={redirectUrl}
                onChange={(e) => setRedirectUrl(e.target.value)}
                disabled={complete.isPending}
            />
            <Button
                variant="contained"
                onClick={handleComplete}
                disabled={!redirectUrl.trim() || complete.isPending}
            >
                {complete.isPending ? 'Completing...' : 'Complete'}
            </Button>
            {complete.error && (
                <Typography variant="body2" color="error">
                    {complete.error.message}
                </Typography>
            )}
        </>
    );
}
