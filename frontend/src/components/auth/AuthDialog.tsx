import { UserRoundKeyIcon } from 'lucide-react';
import { useState } from 'react';
import { Button, DialogContent, Link, Stack, Typography } from '@mui/material';
import { useMutation } from '@tanstack/react-query';

import { startAuthMutationOptions } from '@/api/auth';
import { Dialog } from '@/components/common/dialogs';
import { AuthFlow } from '@/pythonTypes';

import { InputAuthFlow } from './InputAuthFlow';
import { PinAuthFlow } from './PinAuthFlow';

/** Modal for the auth flow of a single provider.
 *
 * Starts the flow, opens the provider's login page and delegates the
 * completion step to the PKCE or PIN flow component.
 */
export function AuthDialog({
    provider,
    onClose,
}: {
    provider: string;
    onClose: () => void;
}) {
    const start = useMutation(startAuthMutationOptions(provider));
    const [flow, setFlow] = useState<AuthFlow | null>(null);
    const [popupBlocked, setPopupBlocked] = useState(false);

    const handleOpenLogin = () => {
        start.mutate(undefined, {
            onSuccess: (flow) => {
                setFlow(flow);
                // `noopener` would make window.open() return null even when
                // the popup opens, so drop the opener reference manually to
                // still detect a blocked popup and offer the URL as a link.
                const popup = window.open(flow.url, '_blank');
                if (popup) {
                    popup.opener = null;
                }
                setPopupBlocked(!popup);
            },
        });
    };

    const handleClose = (
        _event: object,
        reason: 'backdropClick' | 'escapeKeyDown' | 'xIconClick'
    ) => {
        // Don't close on backdrop clicks; the in-progress flow would be lost.
        if (reason === 'backdropClick') return;
        onClose();
    };

    return (
        <Dialog
            open
            onClose={handleClose}
            title={`Authenticate ${provider}`}
            title_icon={<UserRoundKeyIcon />}
        >
            <DialogContent>
                <Stack spacing={2}>
                    <Typography variant="body2">
                        Log in with your {provider} account to authenticate:
                    </Typography>
                    <ol style={{ margin: 0, paddingLeft: 20 }}>
                        <li>Click &quot;Open login page&quot; below.</li>
                        <li>Log in and approve the access.</li>
                    </ol>
                    <Button
                        variant="contained"
                        onClick={handleOpenLogin}
                        disabled={start.isPending}
                    >
                        {start.isPending ? 'Opening...' : 'Open login page'}
                    </Button>
                    {flow && flow.flow_type !== 'pin' && (
                        <InputAuthFlow
                            key={flow.flow_id}
                            provider={provider}
                            flowId={flow.flow_id}
                            flowType={flow.flow_type}
                            onClose={onClose}
                        />
                    )}
                    {flow?.flow_type === 'pin' && (
                        <PinAuthFlow
                            key={flow.flow_id}
                            provider={provider}
                            flowId={flow.flow_id}
                            onClose={onClose}
                        />
                    )}
                    {popupBlocked && flow && (
                        <Typography variant="body2">
                            Your browser blocked the popup. Open{' '}
                            <Link
                                href={flow.url}
                                target="_blank"
                                rel="noopener noreferrer"
                            >
                                the login page
                            </Link>{' '}
                            manually.
                        </Typography>
                    )}
                    {start.error && (
                        <Typography variant="body2" color="error">
                            {start.error.message}
                        </Typography>
                    )}
                </Stack>
            </DialogContent>
        </Dialog>
    );
}
