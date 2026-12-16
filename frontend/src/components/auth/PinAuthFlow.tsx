import { useEffect } from 'react';
import { Button, Typography } from '@mui/material';
import { useMutation } from '@tanstack/react-query';

import { completeAuthMutationOptions } from '@/api/auth';

/** PIN completion step: poll until the provider grants access. */
export function PinAuthFlow({
    provider,
    flowId,
    onClose,
}: {
    provider: string;
    flowId: string;
    onClose: () => void;
}) {
    const complete = useMutation(completeAuthMutationOptions(provider));
    const { mutate: completeFlow, isPending, data, error } = complete;
    const authenticated = data?.authenticated ?? false;

    useEffect(() => {
        if (authenticated) {
            onClose();
        }
    }, [authenticated, onClose]);

    useEffect(() => {
        if (authenticated || error || isPending) {
            return;
        }
        const timer = setTimeout(() => {
            completeFlow({ flow_id: flowId });
        }, 3000);
        return () => clearTimeout(timer);
    }, [authenticated, error, isPending, completeFlow, flowId]);

    return (
        <>
            <ol start={3} style={{ margin: 0, paddingLeft: 20 }}>
                <li>
                    Keep this dialog open; it closes automatically once access
                    is granted.
                </li>
            </ol>
            {error ? (
                <>
                    <Typography variant="body2" color="error">
                        {error.message}
                    </Typography>
                    <Button
                        variant="outlined"
                        onClick={() => completeFlow({ flow_id: flowId })}
                        disabled={isPending}
                    >
                        Retry
                    </Button>
                </>
            ) : (
                <Typography variant="body2">
                    Waiting for authorization...
                </Typography>
            )}
        </>
    );
}
