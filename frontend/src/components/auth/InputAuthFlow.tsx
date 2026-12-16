import { useEffect, useState } from 'react';
import { Button, TextField, Typography } from '@mui/material';
import { useMutation } from '@tanstack/react-query';

import { completeAuthMutationOptions } from '@/api/auth';

/** Completion step for flows that need a pasted value (redirect URL or code). */
export function InputAuthFlow({
    provider,
    flowId,
    flowType,
    onClose,
}: {
    provider: string;
    flowId: string;
    flowType: 'pkce' | 'oauth1';
    onClose: () => void;
}) {
    const complete = useMutation(completeAuthMutationOptions(provider));
    const [redirectUrl, setRedirectUrl] = useState('');
    const authenticated = complete.data?.authenticated ?? false;
    const isOAuth1 = flowType === 'oauth1';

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
                    {isOAuth1 ? (
                        <>
                            Log in and authorize access on the page that opened.
                            It shows a verification code. Copy it.
                        </>
                    ) : (
                        <>
                            You will be redirected to a page that fails to load.
                            Copy the full URL from the address bar.
                        </>
                    )}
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
                label={isOAuth1 ? 'Verification code' : 'Redirect URL'}
                placeholder={
                    isOAuth1
                        ? 'Paste the verification code'
                        : 'https://localhost/?code=...&state=...'
                }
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
